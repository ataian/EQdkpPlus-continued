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

define('EQDKP_INC', true);
$eqdkp_root_path = './';
define('NO_MMODE_REDIRECT', true);

//Create no session for external portal modules.
//Using Get here is neccessary, because input class not loaded yet and not working with the user input
if(isset($_GET['out']) && $_GET['out'] == 'portal'){
	define('NO_NEW_SESSION', true);
}

include_once($eqdkp_root_path . 'common.php');

$myOut = '';

if (registry::register('config')->get('pk_maintenance_mode')){
	if (registry::register('input')->get('format') == 'json'){
		$myOut = json_encode(array('status' => 0, 'error' => 'maintenance'));
	} else {
		$myOut = '<?xml version="1.0" encoding="UTF-8"?><response><status>0</status><error>maintenance</error></response>';
	}
	echo($myOut);
	exit;
}

if(registry::register('input')->get('out') != ''){

	switch (registry::register('input')->get('out')){

		case 'comments':
			if(registry::register('input')->get('deleteid', 0)){
				registry::register('comments')->Delete(registry::register('input')->get('page'), registry::register('input')->get('replies', 0));
			}elseif(registry::register('input')->get('comment', '', 'htmlescape')){
				registry::register('comments')->Save();
			}else{
				echo registry::register('comments')->Content(registry::register('input')->get('attach_id'), registry::register('input')->get('page'), registry::register('input')->get('replies', 0));
			}
			exit;
		break;

		case 'xsd': $myOut = $eqdkp_root_path.'core/xsd/data_export.xsd';
			break;

		case 'xml':

				if (registry::register('input')->get('data', '') != ''){
					$encrypt = registry::register('encrypt');
					$data = unserialize_noclasses($encrypt->decrypt(rawurldecode(registry::register('input')->get('data'))));
					if ($data){
						$userid = registry::fetch('user')->getUserIDfromExchangeKey(registry::register('input')->get('key', ''));
						foreach($data['perms'] as $perm){
							if (!registry::fetch('user')->check_auth($perm, false, $userid)){
								$myOut = '<?xml version="1.0" encoding="UTF-8"?><response><status>0</status><error>access denied</error></response>';
								echo($myOut);
								exit;
							}
						}
						$myOut = registry::register('file_handler')->FileLink('rss/'.$data['url'], 'eqdkp', 'relative');
					}

				}

		break;

		// generate an ical feed
		case 'icalfeed':
			$user = registry::fetch('user');
			$userid = $user->getUserIDfromExchangeKey(registry::register('input')->get('key', ''));
			if(registry::register('input')->get('module', '') !== 'calendar'
				|| !$user->check_pageobject('calendarevent', false, $userid)){
				die('Permission denied');
			}

			$v = create_ical_calendar();
			$eventsfilter = match (registry::register('input')->get('type', 'raids')) {
				'raids' => true,
				'appointments' => 'appointments',
				default => false,
			};
			$calendars = registry::register('input')->get('calendars', '');
			$calendarIds = $calendars ? explode(',', $calendars) : false;
			$caleventids = registry::register('plus_datahandler')->get('calendar_events', 'id_list', array(
				$eventsfilter, registry::register('time')->createRepeatableEvents(registry::register('time')->time, -30),
				PHP_INT_MAX, $calendarIds, false, $userid,
			));

			if(is_array($caleventids) && count($caleventids) > 0){
				foreach($caleventids as $calid){

					// the attendee stuff
					$raidcal_status = registry::register('config')->get('calendar_raid_status');
					$raidstatus = array();
					if(is_array($raidcal_status)){
						foreach($raidcal_status as $raidcalstat_id){
							if($raidcalstat_id != 4){
								$raidstatus[$raidcalstat_id]	= registry::fetch('user')->lang(array('raidevent_raid_status', $raidcalstat_id));
							}
						}
					}

					// Build the Attendee Array
					$attendees = array();
					$attendees_raw = registry::register('plus_datahandler')->get('calendar_raids_attendees', 'attendees', array($calid));
					if(is_array($attendees_raw)){
						foreach($attendees_raw as $attendeeid=>$attendeerow){
							$attendees[$attendeerow['signup_status']][$attendeeid] = registry::register('plus_datahandler')->get('member', 'name', array($attendeeid));
						}
					}

					// Build the guest array
					if(registry::register('config')->get('calendar_raid_guests') > 0){
						$guestarray = registry::register('plus_datahandler')->get('calendar_raids_guests', 'members', array($calid));
						if(is_array($guestarray)){
							foreach($guestarray as $guest_row){
								$attendees[(int)$guest_row['status']][] = $guest_row['name'];
							}
						}
					}

					// get the status counts
					$counts = array();
					if(is_array($raidstatus)){
						foreach($raidstatus as $statusid=>$statusname){
							$counts[$statusid]  = ((isset($attendees[$statusid])) ? count($attendees[$statusid]) : 0);
						}
					}

					// Build the user attendance
					$description_usercontent	= false;
					if(isset($userid) && $userid > 0){
						$attendancestatus	= registry::register('plus_datahandler')->get('calendar_raids_attendees', 'html_status', array($calid, $userid, false));
						if($attendancestatus != ''){
							$description_usercontent	= registry::fetch('user')->lang('calendar_export_statustext').' '.registry::fetch('user')->lang(array('raidevent_raid_status', $attendancestatus));
						}
					}

					// build the description data
					$description_data = registry::register('plus_datahandler')->get('calendar_events', 'notes', array($calid));
					if($description_usercontent) { $description_data	.= '\n'.$description_usercontent; }
					$description_data	.= (!empty($description_data)) ? '\n\n' : '';
					if(is_array($counts) && count($counts) > 0){
						foreach($counts as $countid=>$countdata){
							$description_data .= $raidstatus[$countid].' ('.$countdata.'): '.((isset($attendees[$countid]) && count($attendees[$countid]) > 0) ? implode(', ',$attendees[$countid]) : '--').'\n';
						}
					}

					$e = add_ical_event($v,
						registry::register('plus_datahandler')->get('calendar_events', 'time_start', array($calid)),
						registry::register('plus_datahandler')->get('calendar_events', 'time_end', array($calid)),
						registry::register('plus_datahandler')->get('calendar_events', 'name', array($calid)),
						rtrim($description_data),
						'raid-'.$calid.'@'.registry::register('config')->get('server_name')
					);

					if($description_usercontent){
						// The reminder belongs to the raid event itself. A cloned component
						// became a second VEVENT with its own UID, so the raid showed up
						// twice in every calendar client that renders reminders.
						$e->newValarm()
							->setAction('DISPLAY')
							->setDescription($e->getSummary())
							->setTrigger('-PT1H');
					}
				}
			}

			header('Content-type: text/calendar; charset=utf-8;');
			header('Content-Disposition: attachment; filename=raidevents.ics');
			header('Cache-Control: max-age=10');
			echo $v->createCalendar();
			exit;

		case 'chartooltip':
			header('content-type: text/html; charset=UTF-8');
			echo registry::register('game')->chartooltip(registry::register('input')->get('charid', 0));
			exit;
		break;

		case 'portal':
			header('content-type: text/html; charset=UTF-8');
			registry::register('core')->cors_headers();
			echo registry::register('portal')->get_module_external(registry::register('input')->get('id', 0));
			exit;
		break;

		case 'socialcounts':
			header('Content-type: application/json; charset=utf-8');
			echo registry::register('socialplugins')->getSocialButtonCount(rawurldecode(registry::register('input')->get('url')), registry::register('input')->get('target'));
			exit;
		break;

		case 'styles':
			header('content-type: text/html; charset=UTF-8');
			$out = '<table class="table fullwidth colorswitch hoverrows">';
			$intCurrentStyle = register('user')->style['style_id'];
			foreach(register('pdh')->get('styles', 'styles', array(0, false)) as $styleid=>$row){
					$plugin_code = $row['template_path'];
					if (file_exists(registry::get_const('root_path').'templates/'.$plugin_code.'/screenshot.png' )){
						$screenshot = '<img src="'.registry::get_const('server_path').'templates/'.$plugin_code.'/screenshot.png" style="max-width:200px;" alt="" />';
					} elseif(file_exists(registry::get_const('root_path').'templates/'.$plugin_code.'/screenshot.jpg' )){
						$screenshot = '<img src="'.registry::get_const('server_path').'templates/'.$plugin_code.'/screenshot.jpg" style="max-width:200px;" alt="" />';
					} else $screenshot = "<img src='".registry::get_const('server_path')."images/global/default-image.svg' />";
					if($styleid == $intCurrentStyle){
						$current = " <i class='fa fa-check-circle fa-lg'></i>";
					} else $current = "";
					$url = sanitizeText($_SERVER['HTTP_REFERER'] ?? '');
					$link = sanitize(preg_replace('#style\=([0-9]*)#', "", preg_replace('#&style\=([0-9]*)#', "", $url))).((strpos($url, "?") === false) ? '?' : '&').'style='.$styleid;

					$out .= '<tr><td width="10"><a href="'.$link.'">'.$screenshot.'</a></td><td><a href="'.$link.'">'.$row['style_name'].$current.'</a></td></tr>';
			}
			$out .= '</table>';
			echo $out;
			exit;
		break;

		case 'placepicker':
			//Only for logged in users
			if (!registry::fetch('user')->is_signedin()){
				echo 'Permission denied';
				exit;
			}

			$searchterm	= registry::register('input')->get('term', '');
			$result		= register('geoloc')->getAutocompleteResult($searchterm, registry::fetch('user')->lang('XML_LANG'));
			
			$out	= array();
			foreach($result['features'] as $resultkey=>$resultdata){
				
				$result_name	= $resultdata['properties']['name'];
				$result_city	= $resultdata['properties']['city'];
				$result_country	= $resultdata['properties']['country'];

				if($resultdata['properties']['osm_value'] == 'city'){
					$out[$resultkey]	= (strlen($result_city)) ? $result_city : $result_name;
					if($result_country){
						$out[$resultkey]	.= ', '.$result_country;
					}
				} elseif($resultdata['properties']['osm_value'] == 'residential') {
					$out[$resultkey] = $result_name;
					$out[$resultkey]	.= ', '.$result_city;
					if($result_country){
						$out[$resultkey]	.= ', '.$result_country;
					}
				} elseif($resultdata['properties']['osm_key'] == 'building') {
					$out[$resultkey] = $resultdata['properties']['street'].' ';
					$out[$resultkey] .= $resultdata['properties']['housenumber'];
					$out[$resultkey]	.= ', '.$result_city;
					if($result_country){
						$out[$resultkey]	.= ', '.$result_country;
					}
				}
			}
			echo json_encode(array_values($out));
			exit;
		break;
	}



	if(is_file($myOut)){
			ob_end_clean();
			ob_start();
			header('content-type: text/html; charset=UTF-8');
			$outdata = file_get_contents($myOut);
			echo((isset($outdata)) ? $outdata : '<?xml version="1.0" encoding="UTF-8"?><response><status>0</status><error>no data</error></response>');
	}else{
		echo '<?xml version="1.0" encoding="UTF-8"?><response><status>0</status><error>no file</error></response>';
	}
	exit;
}else{
	echo '<?xml version="1.0" encoding="UTF-8"?><response><status>0</status><error>no selection</error></response>';
	exit;
}

?>
