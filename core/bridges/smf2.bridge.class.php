<?php
/*	Project:	EQdkp-Plus
 *	Package:	EQdkp-plus
 *	Link:		http://eqdkp-plus.eu
 *
 *	Copyright (C) 2006-2016 EQdkp-Plus Developer Team
 *
 *	This program is free software: you can redistribute it and/or modify
 *	it under the terms of the GNU Affero General Public License as published
 *	by the Free Software Foundation, either version 3 of the License, or
 *	(at your option) any later version.
 *
 *	This program is distributed in the hope that it will be useful,
 *	but WITHOUT ANY WARRANTY; without even the implied warranty of
 *	MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 *	GNU Affero General Public License for more details.
 *
 *	You should have received a copy of the GNU Affero General Public License
 *	along with this program.  If not, see <http://www.gnu.org/licenses/>.
 */

if ( !defined('EQDKP_INC') ){
	header('HTTP/1.0 404 Not Found');exit;
}

class smf2_bridge extends bridge_generic {

	public static $name = "SMF 2";

	public $data = array(
		//Data
		'groups' => array( //Where I find the Usergroup
			'table'	=> 'membergroups', //without prefix
			'id'	=> 'id_group',
			'name'	=> 'group_name',
			'QUERY'	=> '',
		),
		'user_group' => array( //Zuordnung User zu Gruppe
			'QUERY'	=> '',
			'FUNCTION'	=> 'smf2_get_user_groups',
		),
		'user'	=> array( //User
			'table'	=> 'members',
			'id'	=> 'id_member',
			'name'	=> 'member_name',
			'where'	=> 'member_name',
			'password' => 'passwd',
			'email'	=> 'email_address',
			'salt'	=> 'password_salt',
			'QUERY'	=> '',
		),
	);

	public $settings = array(
		'cmsbridge_disable_sso'	=> array(
			'type'	=> 'radio',
		),
		'cmsbridge_disable_sync' => array(
			'type'	=> 'radio',
		),
		'cmsbridge_sso_cookiename'	=> array(
			'type'	=> 'text',
		),
		'cmsbridge_sso_cookiedomain' => array(
			'type'	=> 'text',
		),
	);

	public function check_password($password, $hash, $strSalt = '', $strUsername = "", $arrUserdata=array()){
		//Use normal strtolower and not utf8_strotolower, because SMF2 does the same...
		if (sha1(strtolower($strUsername).$password) === $hash){
			return true;
		}

		if (sha1(strtolower(utf8_decode($strUsername)).$password) === $hash){
			return true;
		}

		if (sha1(utf8_strtolower($strUsername).$password) === $hash){
			return true;
		}


		return false;
	}

	public function smf2_get_user_groups($intUserID){
		$query = $this->bridgedb->prepare("SELECT id_group, id_post_group, additional_groups FROM ".$this->prefix."members WHERE id_member=?")->execute($intUserID);
		$arrReturn = array();
		if ($query){
			$result = $query->fetchAssoc();
			$arrReturn[] = (int)$result['id_group'];
			$arrReturn[] = (int)$result['id_post_group'];

			$arrAditionalGroups = explode(',', $result['additional_groups']);
			if (is_array($arrAditionalGroups)){
				foreach ($arrAditionalGroups as $group){
					$arrReturn[] = (int)$group;
				}
			}
		}

		return $arrReturn;
	}

	public function complete_login($intUserID, $arrUserdata, $boolRemember){
		if ($intUserID <= 0 || (int)$this->config->get('cmsbridge_disable_sso') === 1
			|| (int)$arrUserdata['is_activated'] !== 1 || (int)$arrUserdata['id'] <= 0
			|| empty($arrUserdata['passwd']) || empty($arrUserdata['password_salt'])) return;
		$arrSettings = $this->forum_cookie_settings();
		if (!$arrSettings) return;
		list($cookiename, $authSecret) = $arrSettings;

		$strCurrentCookie = $_COOKIE[$cookiename] ?? '';
		if (!is_string($strCurrentCookie)) return;
		$arrCookie = $this->forum_cookie_data($strCurrentCookie);
		$strPassword = hash_hmac('sha1', sha1($arrUserdata['passwd'].$arrUserdata['password_salt']), $authSecret);
		$strPrevious = self::ownership_entry($strCurrentCookie, $this->in->getEQdkpCookie('smf2_login'));
		$blnOwned = $strPrevious !== ''
			&& hash_equals(self::login_owner($intUserID, $cookiename, $strCurrentCookie), substr($strPrevious, 64));
		// Retire the obsolete shadowing cookie even when the native root cookie is kept.
		setcookie($cookiename, '', time() - 3600, '/forum/');
		if (!$blnOwned && $arrCookie && (int)$arrCookie[0] === (int)$arrUserdata['id'] && $arrCookie[2] > time()
			&& hash_equals($strPassword, $arrCookie[1])) return;

		// Match Portal's remembered cookie lifetime. The native payload still carries a timestamp for session cookies.
		$intExpires = time() + 2592000;
		$intBrowserExpires = $boolRemember ? $intExpires : 0;
		$strCookie = serialize(array((int)$arrUserdata['id'], $strPassword, $intExpires, 0));
		$strMarker = hash('sha256', $strCookie).self::login_owner($intUserID, $cookiename, $strCookie);
		$intOwnerExpires = $intBrowserExpires;
		if ($strPrevious !== ''){
			// Keep the proof for the currently presented cookie if the new Forum cookie cannot be queued.
			$strMarker .= ':'.$strPrevious;
			$intOwnerExpires = max($intOwnerExpires, (int)($arrCookie[2] ?? $intExpires));
		}
		if (!set_cookie('smf2_login', $strMarker, $intOwnerExpires)) return;
		setcookie($cookiename, $strCookie, $intBrowserExpires, '/');
	}

	private function forum_cookie_settings(){
		if (!registry::get_const('encryptionKey')) return false;
		$strSettings = dirname(__DIR__, 3).'/forum/Settings.php';
		if (!is_readable($strSettings)) return false;
		require $strSettings;
		if (empty($auth_secret) || !empty($cookie_no_auth_secret) || empty($cookiename)
			|| $cookiename !== $this->config->get('cmsbridge_sso_cookiename') || $db_prefix !== $this->prefix
			|| $boardurl !== rtrim($this->config->get('cmsbridge_url'), '/')) return false;

		// shortcut: this capture uses native host-only root scope, extend scope handling if SMF settings change.
		$objScope = $this->bridgedb->query("SELECT variable FROM ".$this->prefix."settings
			WHERE variable IN ('localCookies', 'globalCookies', 'secureCookies', 'forum_alias_urls') AND value NOT IN ('', '0')");
		if (!$objScope || $objScope->numRows) return false;
		return array($cookiename, $auth_secret);
	}

	private function forum_cookie_data($strCookie){
		// Restrict decoding to SMF's numeric member, signature, expiry, and cookie-scope fields.
		if (!preg_match('~\Aa:[34]:\{i:0;(?:i:\d{1,6}|s:[1-8]:"\d{1,8}");i:1;s:40:"[a-fA-F0-9]{40}";i:2;[id]:\d{1,14};(?:i:3;i:\d;)?\}\z~', $strCookie)) return false;
		return @unserialize_noclasses($strCookie);
	}

	private static function ownership_entry($strCookie, $strMarker){
		if ($strCookie === '') return '';
		$strFingerprint = hash('sha256', $strCookie);
		// Existing ownership markers are a single digest without a fingerprint.
		if (preg_match('/\A[a-f0-9]{64}\z/', $strMarker)) return $strFingerprint.$strMarker;
		foreach (explode(':', $strMarker, 2) as $strEntry){
			if (preg_match('/\A[a-f0-9]{128}\z/', $strEntry) && substr($strEntry, 0, 64) === $strFingerprint) return $strEntry;
		}
		return '';
	}

	private static function login_owner($intUserID, $strCookieName, $strCookie){
		return hash_hmac('sha256', 'smf2-login:'.$intUserID.':'.$strCookieName.':'.$strCookie, registry::get_const('encryptionKey'));
	}

	public static function expire_owned_login($intUserID, $strMarker) {
		if ($intUserID <= 0 || !registry::get_const('encryptionKey')) return false;

		// The Portal marker proves ownership of bytes issued at the host-only root scope.
		// Use SMF's active cookie name even if the Portal bridge setting was edited.
		$strSettings = dirname(__DIR__, 3).'/forum/Settings.php';
		if (!is_readable($strSettings)) return false;
		require $strSettings;
		if (!is_string($cookiename ?? null) || $cookiename === '') return false;

		$strCookie = $_COOKIE[$cookiename] ?? '';
		if (!is_string($strCookie)) return false;
		$strOwner = self::ownership_entry($strCookie, $strMarker);
		if ($strOwner === '') return true;
		if (!hash_equals(self::login_owner($intUserID, $cookiename, $strCookie), substr($strOwner, 64))) return false;
		if (!setcookie($cookiename, '', time() - 3600, '/')) return false;
		set_cookie('smf2_login', '', -1);
		return true;
	}

	public function sync($arrUserdata){
		if ($this->config->get('cmsbridge_disable_sync') == '1'){
			return false;
		}
		$sync_array = array(
			'icq' 			=> $arrUserdata['icq'],
			'town'			=> $arrUserdata['location'],
			'birthday'		=> $this->_handle_birthday($arrUserdata['birthdate']),
			'gender'		=> $arrUserdata['gender'],
		);
		return $sync_array;
	}

	public function sync_fields(){
		return array(
			'icq'		=> 'ICQ',
			'birthday'	=> 'Birthday',
			'town'		=> 'Town',
			'gender'	=> 'Gender',
		);
	}

	private function _handle_birthday($date){
		list($y, $m, $d) = explode('-', $date);
		if ($y != '' && $y != 0 && $m != '' && $m != 0 && $d != '' && $d != 0){
			return $this->time->mktime(2, 1, 0, $m, $d, $y);
		}
		return 0;
	}

}
