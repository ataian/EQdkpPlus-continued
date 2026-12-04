<?php
/*	Project:	EQdkp-Plus
 *	Package:	WoWprogress Portal Module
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

if(!defined('EQDKP_INC')){
	header('HTTP/1.0 404 Not Found');exit;
}

class wowprogress_portal extends portal_generic {
	public static $shortcuts = array('puf'	=> 'urlfetcher');

	protected static $path = 'wowprogress';
	protected static $data = array(
		'name'			=> 'wowprogress',
		'version'		=> '0.5.1',
		'author'		=> 'GodMod',
		'contact'		=> EQDKP_PROJECT_URL,
		'description'	=> 'Shows the WoW Guildprogress',
		'lang_prefix'	=> 'wowprogress_',
		'icon'			=> 'fa-bar-chart-o',
	);

	protected static $apiLevel = 20;

	public function get_settings($state){
		return array();
	}

	/**
	 * Blockkopf ist der Link aufs Gildenprofil; im ACP bleibt der Modulname stehen.
	 */
	public function get_header() {
		$customHeader = $this->config('custom_header');
		if($customHeader && strlen($customHeader)) return $customHeader;

		if(defined('IN_ADMIN') && IN_ADMIN === true){
			return $this->user->lang(static::$path, true, false);
		}

		return '<a href="'.sanitize($this->buildProfileURL()).'" target="_blank" rel="noopener">Raider.IO</a>';
	}

	public function output() {
		if ($this->game->get_game() != "wow") return $this->user->lang('wp_wow_only');

		$strOut = $this->pdc->get('portal.module.wowprogress.'.$this->user->lang_name,false,true);

		if($strOut === NULL){
			$arrResult = $this->fetchRankings();
			if($arrResult === false){
				return '<div class="wowprogress_unavailable">'.$this->user->lang('wp_unavailable').'</div>';
			}
			$strOut = $this->renderRankings($arrResult);
			$this->pdc->put('portal.module.wowprogress.'.$this->user->lang_name,$strOut,3600,false,true);
		}
		return $strOut;
	}

	/**
	 * Holt Fortschritt und Raenge der Gilde von der Raider.IO-API.
	 * Gibt false zurueck, wenn keine verwertbare Antwort kommt.
	 */
	private function fetchRankings() {
		$strResult = $this->puf->fetch($this->buildURL());
		$arrResult = json_decode($strResult, true);

		if(!is_array($arrResult) || !isset($arrResult['raid_rankings']) || !is_array($arrResult['raid_rankings']) || count($arrResult['raid_rankings']) < 1){
			return false;
		}
		return $arrResult;
	}

	private function renderRankings($arrResult) {
		$arrRankings = $arrResult['raid_rankings'];
		$arrProgress = (isset($arrResult['raid_progression']) && is_array($arrResult['raid_progression'])) ? $arrResult['raid_progression'] : array();

		// Hauptraid: das Tier mit den meisten Bossen, bei Gleichstand mehr Mythisch-Kills
		$strTier	= false;
		$intScore	= -1;
		foreach($arrRankings as $strKey => $arrTier){
			$intTotal	= isset($arrProgress[$strKey]['total_bosses']) ? (int)$arrProgress[$strKey]['total_bosses'] : 0;
			$intMythic	= isset($arrProgress[$strKey]['mythic_bosses_killed']) ? (int)$arrProgress[$strKey]['mythic_bosses_killed'] : 0;
			$intTierScore = $intTotal * 1000 + $intMythic;
			if($intTierScore > $intScore){
				$intScore	= $intTierScore;
				$strTier	= $strKey;
			}
		}
		if($strTier === false) return '';

		$arrDiffs = array('normal' => 'wp_normal', 'heroic' => 'wp_heroic', 'mythic' => 'wp_mythic');
		$intTotal = isset($arrProgress[$strTier]['total_bosses']) ? (int)$arrProgress[$strTier]['total_bosses'] : 0;

		$strOut  = '<table class="table fullwidth colorswitch">';
		$strOut .= '<tr><th colspan="4">'.$this->user->lang('wp_ranking').' '.$this->user->lang('wp_current_tier').'</th></tr>';
		$strOut .= '<tr><th></th>';
		foreach($arrDiffs as $strDiff => $strLangKey){
			$strOut .= '<th>'.$this->user->lang($strLangKey).'</th>';
		}
		$strOut .= '</tr>';

		$strOut .= '<tr><td>'.$this->user->lang('wp_progress').'</td>';
		foreach($arrDiffs as $strDiff => $strLangKey){
			$intKilled = isset($arrProgress[$strTier][$strDiff.'_bosses_killed']) ? (int)$arrProgress[$strTier][$strDiff.'_bosses_killed'] : 0;
			$strOut .= '<td>'.$intKilled.'/'.$intTotal.'</td>';
		}
		$strOut .= '</tr>';

		$arrRankLabels = array(
			'world'		=> $this->user->lang('wp_world'),
			'region'	=> strtoupper($this->config->get('uc_server_loc')).'-'.$this->user->lang('wp_rank'),
			'realm'		=> $this->user->lang('wp_realm'),
		);
		foreach($arrRankLabels as $strField => $strLabel){
			$strOut .= '<tr><td>'.$strLabel.'</td>';
			foreach($arrDiffs as $strDiff => $strLangKey){
				$intRank = isset($arrRankings[$strTier][$strDiff][$strField]) ? (int)$arrRankings[$strTier][$strDiff][$strField] : 0;
				$strOut .= '<td>'.(($intRank > 0) ? $intRank : '&ndash;').'</td>';
			}
			$strOut .= '</tr>';
		}
		$strOut .= '</table>';

		return $strOut;
	}

	private function buildProfileURL() {
		$locate	= $this->config->get('uc_server_loc');

		return 'https://raider.io/guilds/'.$locate.'/'.$this->realmPath().'/'.$this->guildPath();
	}

	private function realmPath() {
		$search	= array("'", ' ');

		return urlencode(strtolower(str_replace($search, '-', unsanitize($this->config->get('servername')))));
	}

	private function guildPath() {
		return urlencode(unsanitize($this->config->get('guildtag')));
	}

	private function buildURL() {
		$locate	= $this->config->get('uc_server_loc');

		return 'https://raider.io/api/v1/guilds/profile?region='.$locate.'&realm='.$this->realmPath().'&name='.$this->guildPath().'&fields=raid_progression,raid_rankings';
	}

}
?>
