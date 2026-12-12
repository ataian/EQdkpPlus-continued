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

	public function complete_login($intUserID, $arrUserdata){
		if ($arrUserdata && (int)$arrUserdata['is_activated'] === 1 && (int)$arrUserdata['id'] > 0
			&& !empty($arrUserdata['passwd']) && !empty($arrUserdata['password_salt'])
			&& $this->set_forum_cookie($intUserID, $arrUserdata)) return;

		if ($this->in->getEQdkpCookie('smf2_login') !== '') set_cookie('smf2_login', '', -1);
	}

	private function set_forum_cookie($intUserID, $arrUserdata = array()){
		if ($intUserID <= 0 || (int)$this->config->get('cmsbridge_disable_sso') === 1
			|| !$this->config->get('cookie_name') || !$this->config->get('cookie_path')
			|| !registry::get_const('encryptionKey')) return false;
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

		if (!$arrUserdata){
			$strCookie = $_COOKIE[$cookiename] ?? '';
			if (!is_string($strCookie) || $strCookie === '') return false;
			$strOwner = $this->in->getEQdkpCookie('smf2_login');
			if (!hash_equals($this->login_owner($intUserID, $cookiename, $strCookie), $strOwner)) return false;
			return setcookie($cookiename, '', time() - 3600, '/');
		}

		$intExpires = time() + 31536000;
		$strPassword = hash_hmac('sha1', sha1($arrUserdata['passwd'].$arrUserdata['password_salt']), $auth_secret);
		$strCookie = serialize(array((int)$arrUserdata['id'], $strPassword, $intExpires, 0));
		if (!setcookie($cookiename, $strCookie, $intExpires, '/')) return false;
		set_cookie('smf2_login', $this->login_owner($intUserID, $cookiename, $strCookie), $intExpires);
		// Remove the former bridge cookie so it cannot shadow the native cookie.
		setcookie($cookiename, '', time() - 3600, '/forum/');
		return true;
	}

	private function login_owner($intUserID, $strCookieName, $strCookie){
		return hash_hmac('sha256', 'smf2-login:'.$intUserID.':'.$strCookieName.':'.$strCookie, registry::get_const('encryptionKey'));
	}

	public function logout() {
		if ($this->in->getEQdkpCookie('smf2_login') === '') return true;
		$boolCleared = $this->set_forum_cookie((int)$this->user->data['user_id']);
		set_cookie('smf2_login', '', -1);
		return $boolCleared;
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
