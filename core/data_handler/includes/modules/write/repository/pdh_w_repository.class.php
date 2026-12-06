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

if(!defined('EQDKP_INC')) {
	die('Do not access this file directly.');
}

if(!class_exists('pdh_w_repository')) {
	class pdh_w_repository extends pdh_w_generic {

		public function insert($arrData){
			$objQuery = $this->db->prepare("INSERT INTO __repository :p")->set($arrData)->execute();
			$this->pdh->enqueue_hook('repository_update');
		}

		public function reset() {
			if(!$this->db->query("TRUNCATE TABLE __repository;")) return false;
			$this->pdh->enqueue_hook('repository_update');
			return true;
		}

		public function resetForCoreVersion($version) {
			$db = $this->db;
			if(!$db->query('START TRANSACTION')) return false;

			$committed = false;
			try {
				// Recheck under the row lock so concurrent startup requests cannot reset twice.
				$result = $db->query("SELECT config_value FROM __config WHERE config_name='plus_version' AND config_plugin='core' FOR UPDATE");
				if(!$result) return false;

				$row = $result->fetchAssoc();
				$storedVersion = (string) ($row['config_value'] ?? '');
				$advance = version_compare($storedVersion, $version, '<');
				if($advance){
					$write = $row ? 'REPLACE' : 'INSERT';
					$statement = $db->prepare("$write INTO __config (config_name, config_plugin, config_value) VALUES ('plus_version', 'core', ?)");
					if(!$statement->execute($version) || !$db->query('DELETE FROM __repository')) return false;
				}

				$committed = (bool) $db->query('COMMIT');
				if(!$committed) return false;
			} finally {
				if(!$committed) $db->query('ROLLBACK');
			}

			if($advance) $this->pdh->enqueue_hook('repository_update');
			return $advance ? $version : $storedVersion;
		}

		public function setUpdateTime($time){
			$objQuery = $this->db->prepare("UPDATE __repository :p")->set(array(
				'updated' => $time,
			))->execute();
			$this->pdh->enqueue_hook('repository_update');
		}
	}
}
