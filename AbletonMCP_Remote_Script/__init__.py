# AbletonMCP/init.py
from __future__ import absolute_import, print_function, unicode_literals

from _Framework.ControlSurface import ControlSurface
import socket
import json
import math
import threading
import time
import traceback

# Change queue import for Python 2
try:
    import Queue as queue  # Python 2
except ImportError:
    import queue  # Python 3

# Constants for socket communication
DEFAULT_PORT = 9877
HOST = "localhost"

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def _is_number(value):
    """A finite int/float. bool is excluded: True would otherwise pass as pitch 1."""
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def validate_notes(notes):
    """Check note dicts and convert them to the tuples Clip.set_notes expects.

    Raises ValueError naming the offending notes, so nothing half-written ever
    reaches a clip. pitch and start_time are required: silently landing a
    note with no pitch on C3 hides the caller's bug.
    """
    live_notes = []
    problems = []
    for i, note in enumerate(notes):
        if not isinstance(note, dict):
            problems.append("note {0}: expected an object, got {1!r}".format(i, note))
            continue
        pitch = note.get("pitch")
        start_time = note.get("start_time")
        duration = note.get("duration", 0.25)
        velocity = note.get("velocity", 100)
        mute = note.get("mute", False)
        reasons = []
        if not _is_number(pitch) or pitch != int(pitch) or not 0 <= pitch <= 127:
            reasons.append("pitch must be an integer 0-127, got {0!r}".format(pitch))
        if not _is_number(start_time) or start_time < 0:
            reasons.append("start_time must be a number >= 0, got {0!r}".format(start_time))
        if not _is_number(duration) or duration <= 0:
            reasons.append("duration must be a number > 0, got {0!r}".format(duration))
        if not _is_number(velocity) or not 0 <= velocity <= 127:
            reasons.append("velocity must be a number 0-127, got {0!r}".format(velocity))
        if not isinstance(mute, bool):
            reasons.append("mute must be true or false, got {0!r}".format(mute))
        if reasons:
            problems.append("note {0}: {1}".format(i, ", ".join(reasons)))
        else:
            velocity = int(velocity) if velocity == int(velocity) else float(velocity)
            live_notes.append((int(pitch), float(start_time), float(duration), velocity, mute))
    if problems:
        shown = problems[:5]
        if len(problems) > 5:
            shown.append("and {0} more".format(len(problems) - 5))
        raise ValueError("Invalid notes: " + "; ".join(shown))
    return live_notes

def create_instance(c_instance):
    """Create and return the AbletonMCP script instance"""
    return AbletonMCP(c_instance)

class AbletonMCP(ControlSurface):
    """AbletonMCP Remote Script for Ableton Live"""
    
    def __init__(self, c_instance):
        """Initialize the control surface"""
        ControlSurface.__init__(self, c_instance)
        self.log_message("AbletonMCP Remote Script initializing...")
        
        # Socket server for communication
        self.server = None
        self.client_threads = []
        self.server_thread = None
        self.running = False
        
        # Cache the song reference for easier access
        self._song = self.song()
        
        # Start the socket server
        self.start_server()
        
        self.log_message("AbletonMCP initialized")
        
        # Show a message in Ableton
        self.show_message("AbletonMCP: Listening for commands on port " + str(DEFAULT_PORT))
    
    def disconnect(self):
        """Called when Ableton closes or the control surface is removed"""
        self.log_message("AbletonMCP disconnecting...")
        self.running = False
        
        # Stop the server
        if self.server:
            try:
                self.server.close()
            except:
                pass
        
        # Wait for the server thread to exit
        if self.server_thread and self.server_thread.is_alive():
            self.server_thread.join(1.0)
            
        # Clean up any client threads
        for client_thread in self.client_threads[:]:
            if client_thread.is_alive():
                # We don't join them as they might be stuck
                self.log_message("Client thread still alive during disconnect")
        
        ControlSurface.disconnect(self)
        self.log_message("AbletonMCP disconnected")
    
    def start_server(self):
        """Start the socket server in a separate thread"""
        try:
            self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.server.bind((HOST, DEFAULT_PORT))
            self.server.listen(5)  # Allow up to 5 pending connections
            
            self.running = True
            self.server_thread = threading.Thread(target=self._server_thread)
            self.server_thread.daemon = True
            self.server_thread.start()
            
            self.log_message("Server started on port " + str(DEFAULT_PORT))
        except Exception as e:
            self.log_message("Error starting server: " + str(e))
            self.show_message("AbletonMCP: Error starting server - " + str(e))
    
    def _server_thread(self):
        """Server thread implementation - handles client connections"""
        try:
            self.log_message("Server thread started")
            # Set a timeout to allow regular checking of running flag
            self.server.settimeout(1.0)
            
            while self.running:
                try:
                    # Accept connections with timeout
                    client, address = self.server.accept()
                    self.log_message("Connection accepted from " + str(address))
                    self.show_message("AbletonMCP: Client connected")
                    
                    # Handle client in a separate thread
                    client_thread = threading.Thread(
                        target=self._handle_client,
                        args=(client,)
                    )
                    client_thread.daemon = True
                    client_thread.start()
                    
                    # Keep track of client threads
                    self.client_threads.append(client_thread)
                    
                    # Clean up finished client threads
                    self.client_threads = [t for t in self.client_threads if t.is_alive()]
                    
                except socket.timeout:
                    # No connection yet, just continue
                    continue
                except Exception as e:
                    if self.running:  # Only log if still running
                        self.log_message("Server accept error: " + str(e))
                    time.sleep(0.5)
            
            self.log_message("Server thread stopped")
        except Exception as e:
            self.log_message("Server thread error: " + str(e))
    
    def _handle_client(self, client):
        """Handle communication with a connected client"""
        self.log_message("Client handler started")
        client.settimeout(None)  # No timeout for client socket
        buffer = ''  # Changed from b'' to '' for Python 2
        
        try:
            while self.running:
                try:
                    # Receive data
                    data = client.recv(8192)
                    
                    if not data:
                        # Client disconnected
                        self.log_message("Client disconnected")
                        break
                    
                    # Accumulate data in buffer with explicit encoding/decoding
                    try:
                        # Python 3: data is bytes, decode to string
                        buffer += data.decode('utf-8')
                    except AttributeError:
                        # Python 2: data is already string
                        buffer += data
                    
                    try:
                        # Try to parse command from buffer
                        command = json.loads(buffer)  # Removed decode('utf-8')
                        buffer = ''  # Clear buffer after successful parse
                        
                        self.log_message("Received command: " + str(command.get("type", "unknown")))
                        
                        # Process the command and get response
                        response = self._process_command(command)
                        
                        # Send the response with explicit encoding
                        try:
                            # Python 3: encode string to bytes
                            client.sendall(json.dumps(response).encode('utf-8'))
                        except AttributeError:
                            # Python 2: string is already bytes
                            client.sendall(json.dumps(response))
                    except ValueError:
                        # Incomplete data, wait for more
                        continue
                        
                except Exception as e:
                    self.log_message("Error handling client data: " + str(e))
                    self.log_message(traceback.format_exc())
                    
                    # Send error response if possible
                    error_response = {
                        "status": "error",
                        "message": str(e)
                    }
                    try:
                        # Python 3: encode string to bytes
                        client.sendall(json.dumps(error_response).encode('utf-8'))
                    except AttributeError:
                        # Python 2: string is already bytes
                        client.sendall(json.dumps(error_response))
                    except:
                        # If we can't send the error, the connection is probably dead
                        break
                    
                    # For serious errors, break the loop
                    if not isinstance(e, ValueError):
                        break
        except Exception as e:
            self.log_message("Error in client handler: " + str(e))
        finally:
            try:
                client.close()
            except:
                pass
            self.log_message("Client handler stopped")
    
    def _process_command(self, command):
        """Process a command from the client and return a response"""
        # Refresh song reference — cached ref can become stale after doc swap
        self._song = self.song()
        command_type = command.get("type", "")
        params = command.get("params", {})
        
        # Initialize response
        response = {
            "status": "success",
            "result": {}
        }
        
        try:
            # Route the command to the appropriate handler
            if command_type == "get_session_info":
                response["result"] = self._get_session_info()
            elif command_type == "get_track_info":
                track_index = params.get("track_index", 0)
                response["result"] = self._get_track_info(track_index)
            elif command_type == "get_track_output_meter":
                track_index = params.get("track_index", 0)
                duration_ms = params.get("duration_ms", 2000)
                interval_ms = params.get("interval_ms", 25)
                response["result"] = self._get_track_output_meter(track_index, duration_ms, interval_ms)
            # Commands that modify Live's state should be scheduled on the main thread
            elif command_type == "get_device_parameters":
                track_index = params.get("track_index", 0)
                device_index = params.get("device_index", 0)
                response["result"] = self._get_device_parameters(track_index, device_index)
            elif command_type == "get_arrangement_info":
                response["result"] = self._get_arrangement_info()
            elif command_type == "get_arrangement_clips":
                track_index = params.get("track_index", 0)
                response["result"] = self._get_arrangement_clips(track_index)
            elif command_type == "get_full_arrangement":
                response["result"] = self._get_full_arrangement()
            elif command_type == "get_locators":
                response["result"] = self._get_locators()
            elif command_type == "get_track_routing":
                response["result"] = self._get_track_routing(params.get("track_index", 0))
            elif command_type == "get_selected_context":
                response["result"] = self._get_selected_context()
            elif command_type == "get_clip_notes":
                track_index = params.get("track_index", 0)
                clip_index = params.get("clip_index", 0)
                response["result"] = self._get_clip_notes(track_index, clip_index)
            elif command_type == "get_arrangement_clip_notes":
                track_index = params.get("track_index", 0)
                arrangement_clip_index = params.get("arrangement_clip_index", 0)
                response["result"] = self._get_arrangement_clip_notes(track_index, arrangement_clip_index)
            elif command_type == "get_clip_envelope":
                track_index = params.get("track_index", 0)
                clip_index = params.get("clip_index", 0)
                device_index = params.get("device_index", 0)
                parameter_index = params.get("parameter_index", 0)
                response["result"] = self._get_clip_envelope(track_index, clip_index, device_index, parameter_index,
                                                             params.get("mixer_parameter", None))
            elif command_type == "record_arrangement":
                # Runs on socket thread with schedule_message for main thread ops
                sections = params.get("sections", [])
                start_time = params.get("start_time", 0.0)
                response["result"] = self._record_arrangement(sections, start_time)
            elif command_type in ["create_midi_track", "set_track_name",
                                 "create_clip", "create_audio_clip", "create_arrangement_audio_clip",
                                 "create_arrangement_midi_clip", "delete_arrangement_clip",
                                 "duplicate_clip_to_arrangement",
                                 "add_notes_to_clip", "set_clip_name", "set_clip_color", "set_track_color",
                                 "set_tempo", "set_song_scale", "fire_clip", "stop_clip",
                                 "start_playback", "stop_playback", "play_arrangement",
                                 "load_browser_item",
                                 "load_instrument_or_effect",
                                 "set_device_parameter", "batch_set_device_parameters",
                                 "set_track_volume", "set_track_panning",
                                 "fire_scene", "set_song_time", "set_record_mode",
                                 "set_arrangement_overdub", "set_back_to_arranger",
                                 "set_arrangement_loop",
                                 "set_track_mute", "set_track_solo",
                                 "delete_clip", "duplicate_clip",
                                 "create_scene", "delete_scene", "set_scene_name",
                                 "create_audio_track", "delete_track",
                                 "delete_device", "duplicate_track", "set_clip_loop",
                                 "set_track_arm", "set_send_level", "set_time_signature",
                                 "set_track_input_routing",
                                 "set_metronome", "set_clip_envelope", "clear_clip_envelope",
                                 "remove_notes_from_clip",
                                 "undo", "redo", "ensure_cue_at_current_time", "remove_cue_at_current_time",
                                 "rename_cue_at_current_time"]:
                # Use a thread-safe approach with a response queue
                response_queue = queue.Queue()
                
                # Define a function to execute on the main thread
                def main_thread_task():
                    try:
                        result = None
                        if command_type == "create_midi_track":
                            index = params.get("index", -1)
                            result = self._create_midi_track(index)
                        elif command_type == "set_track_name":
                            track_index = params.get("track_index", 0)
                            name = params.get("name", "")
                            result = self._set_track_name(track_index, name)
                        elif command_type == "create_clip":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            length = params.get("length", 4.0)
                            result = self._create_clip(track_index, clip_index, length)
                        elif command_type == "create_audio_clip":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            file_path = params.get("file_path", "")
                            result = self._create_audio_clip(track_index, clip_index, file_path)
                        elif command_type == "create_arrangement_audio_clip":
                            track_index = params.get("track_index", 0)
                            file_path = params.get("file_path", "")
                            time = params.get("time", 0.0)
                            length = params.get("length", None)
                            result = self._create_arrangement_audio_clip(track_index, file_path, time, length)
                        elif command_type == "create_arrangement_midi_clip":
                            track_index = params.get("track_index", 0)
                            time = params.get("time", 0.0)
                            length = params.get("length", 4.0)
                            notes = params.get("notes", None)
                            result = self._create_arrangement_midi_clip(track_index, time, length, notes)
                        elif command_type == "duplicate_clip_to_arrangement":
                            result = self._duplicate_clip_to_arrangement(
                                params.get("track_index", 0), params.get("clip_index", 0),
                                params.get("time", 0.0), params.get("length"))
                        elif command_type == "delete_arrangement_clip":
                            track_index = params.get("track_index", 0)
                            arrangement_clip_index = params.get("arrangement_clip_index", 0)
                            result = self._delete_arrangement_clip(track_index, arrangement_clip_index)
                        elif command_type == "add_notes_to_clip":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            notes = params.get("notes", [])
                            result = self._add_notes_to_clip(track_index, clip_index, notes)
                        elif command_type == "set_clip_name":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            name = params.get("name", "")
                            result = self._set_clip_name(track_index, clip_index, name)
                        elif command_type == "set_clip_color":
                            result = self._set_clip_color(params.get("track_index", 0), params.get("clip_index", 0),
                                                          params.get("color_index"), params.get("rgb"))
                        elif command_type == "set_track_color":
                            result = self._set_track_color(params.get("track_index", 0),
                                                           params.get("color_index"), params.get("rgb"))
                        elif command_type == "set_tempo":
                            tempo = params.get("tempo", 120.0)
                            result = self._set_tempo(tempo)
                        elif command_type == "set_song_scale":
                            result = self._set_song_scale(params.get("root_note"), params.get("scale_name"),
                                                          params.get("scale_mode"))
                        elif command_type == "fire_clip":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            result = self._fire_clip(track_index, clip_index)
                        elif command_type == "stop_clip":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            result = self._stop_clip(track_index, clip_index)
                        elif command_type == "start_playback":
                            result = self._start_playback()
                        elif command_type == "stop_playback":
                            result = self._stop_playback()
                        elif command_type == "play_arrangement":
                            time = params.get("time", None)
                            result = self._play_arrangement(time)
                        elif command_type == "load_instrument_or_effect":
                            track_index = params.get("track_index", 0)
                            uri = params.get("uri", "")
                            clip_index = params.get("clip_index", None)
                            result = self._load_browser_item(track_index, uri, clip_index=clip_index)
                        elif command_type == "load_browser_item":
                            track_index = params.get("track_index", 0)
                            item_uri = params.get("item_uri", "")
                            clip_index = params.get("clip_index", None)
                            result = self._load_browser_item(track_index, item_uri, clip_index=clip_index)
                        elif command_type == "set_device_parameter":
                            track_index = params.get("track_index", 0)
                            device_index = params.get("device_index", 0)
                            parameter_index = params.get("parameter_index", 0)
                            value = params.get("value", 0.0)
                            result = self._set_device_parameter(track_index, device_index, parameter_index, value)
                        elif command_type == "batch_set_device_parameters":
                            track_index = params.get("track_index", 0)
                            device_index = params.get("device_index", 0)
                            parameter_indices = params.get("parameter_indices", [])
                            values = params.get("values", [])
                            result = self._batch_set_device_parameters(track_index, device_index, parameter_indices, values)
                        elif command_type == "set_track_volume":
                            track_index = params.get("track_index", 0)
                            volume = params.get("volume", 0.85)
                            result = self._set_track_volume(track_index, volume)
                        elif command_type == "set_track_panning":
                            track_index = params.get("track_index", 0)
                            panning = params.get("panning", 0.0)
                            result = self._set_track_panning(track_index, panning)
                        elif command_type == "fire_scene":
                            scene_index = params.get("scene_index", 0)
                            result = self._fire_scene(scene_index)
                        elif command_type == "set_song_time":
                            time = params.get("time", 0.0)
                            result = self._set_song_time(time)
                        elif command_type == "set_record_mode":
                            on = params.get("on", False)
                            result = self._set_record_mode(on)
                        elif command_type == "set_arrangement_overdub":
                            on = params.get("on", False)
                            result = self._set_arrangement_overdub(on)
                        elif command_type == "set_back_to_arranger":
                            result = self._set_back_to_arranger()
                        elif command_type == "set_arrangement_loop":
                            on = params.get("on", True)
                            start = params.get("start", 0.0)
                            length = params.get("length", 16.0)
                            result = self._set_arrangement_loop(on, start, length)
                        elif command_type == "set_track_mute":
                            track_index = params.get("track_index", 0)
                            mute = params.get("mute", False)
                            result = self._set_track_mute(track_index, mute)
                        elif command_type == "set_track_solo":
                            track_index = params.get("track_index", 0)
                            solo = params.get("solo", False)
                            result = self._set_track_solo(track_index, solo)
                        elif command_type == "delete_clip":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            result = self._delete_clip(track_index, clip_index)
                        elif command_type == "duplicate_clip":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            target_index = params.get("target_index", -1)
                            result = self._duplicate_clip(track_index, clip_index, target_index)
                        elif command_type == "create_scene":
                            index = params.get("index", -1)
                            result = self._create_scene(index)
                        elif command_type == "delete_scene":
                            scene_index = params.get("scene_index", 0)
                            result = self._delete_scene(scene_index)
                        elif command_type == "set_scene_name":
                            scene_index = params.get("scene_index", 0)
                            name = params.get("name", "")
                            result = self._set_scene_name(scene_index, name)
                        elif command_type == "create_audio_track":
                            index = params.get("index", -1)
                            result = self._create_audio_track(index)
                        elif command_type == "delete_track":
                            track_index = params.get("track_index", 0)
                            result = self._delete_track(track_index)
                        elif command_type == "delete_device":
                            track_index = params.get("track_index", 0)
                            device_index = params.get("device_index", 0)
                            result = self._delete_device(track_index, device_index)
                        elif command_type == "duplicate_track":
                            track_index = params.get("track_index", 0)
                            result = self._duplicate_track(track_index)
                        elif command_type == "set_clip_loop":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            loop_start = params.get("loop_start", None)
                            loop_end = params.get("loop_end", None)
                            looping = params.get("looping", None)
                            result = self._set_clip_loop(track_index, clip_index, loop_start, loop_end, looping)
                        elif command_type == "set_track_arm":
                            track_index = params.get("track_index", 0)
                            arm = params.get("arm", False)
                            result = self._set_track_arm(track_index, arm)
                        elif command_type == "set_track_input_routing":
                            result = self._set_track_input_routing(params.get("track_index", 0),
                                                                   params.get("routing_type"),
                                                                   params.get("routing_channel"))
                        elif command_type == "set_send_level":
                            track_index = params.get("track_index", 0)
                            send_index = params.get("send_index", 0)
                            value = params.get("value", 0.0)
                            result = self._set_send_level(track_index, send_index, value)
                        elif command_type == "set_time_signature":
                            numerator = params.get("numerator", 4)
                            denominator = params.get("denominator", 4)
                            result = self._set_time_signature(numerator, denominator)
                        elif command_type == "set_metronome":
                            on = params.get("on", False)
                            result = self._set_metronome(on)
                        elif command_type == "set_clip_envelope":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            parameter_index = params.get("parameter_index", 0)
                            device_index = params.get("device_index", 0)
                            points = params.get("points", [])
                            mixer_parameter = params.get("mixer_parameter", None)
                            result = self._set_clip_envelope(track_index, clip_index, device_index, parameter_index, points, mixer_parameter)
                        elif command_type == "remove_notes_from_clip":
                            result = self._remove_notes_from_clip(
                                params.get("track_index", 0), params.get("clip_index", 0),
                                params.get("pitch", None), params.get("start_time", None),
                                params.get("end_time", None))
                        elif command_type == "clear_clip_envelope":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            parameter_index = params.get("parameter_index", 0)
                            device_index = params.get("device_index", 0)
                            result = self._clear_clip_envelope(track_index, clip_index, device_index, parameter_index, params.get("mixer_parameter", None))
                        elif command_type == "undo":
                            result = self._undo()
                        elif command_type == "redo":
                            result = self._redo()
                        elif command_type == "ensure_cue_at_current_time":
                            name = params.get("name", "")
                            result = self._ensure_cue_at_current_time(name)
                        elif command_type == "remove_cue_at_current_time":
                            result = self._remove_cue_at_current_time()
                        elif command_type == "rename_cue_at_current_time":
                            name = params.get("name", "")
                            result = self._rename_cue_at_current_time(name)

                        # Put the result in the queue
                        response_queue.put({"status": "success", "result": result})
                    except Exception as e:
                        self.log_message("Error in main thread task: " + str(e))
                        self.log_message(traceback.format_exc())
                        response_queue.put({"status": "error", "message": str(e)})
                
                # Schedule the task to run on the main thread
                try:
                    self.schedule_message(0, main_thread_task)
                except AssertionError:
                    # If we're already on the main thread, execute directly
                    main_thread_task()
                
                # Wait for the response with a timeout
                try:
                    cmd_timeout = 300.0 if command_type == "record_arrangement" else 10.0
                    task_response = response_queue.get(timeout=cmd_timeout)
                    if task_response.get("status") == "error":
                        response["status"] = "error"
                        response["message"] = task_response.get("message", "Unknown error")
                    else:
                        response["result"] = task_response.get("result", {})
                except queue.Empty:
                    response["status"] = "error"
                    response["message"] = "Timeout waiting for operation to complete"
            elif command_type == "get_browser_item":
                uri = params.get("uri", None)
                path = params.get("path", None)
                response["result"] = self._get_browser_item(uri, path)
            elif command_type == "get_browser_categories":
                category_type = params.get("category_type", "all")
                response["result"] = self._get_browser_categories(category_type)
            elif command_type == "get_browser_items":
                path = params.get("path", "")
                item_type = params.get("item_type", "all")
                response["result"] = self._get_browser_items(path, item_type)
            # Add the new browser commands
            elif command_type == "get_browser_tree":
                category_type = params.get("category_type", "all")
                response["result"] = self.get_browser_tree(category_type)
            elif command_type == "get_browser_items_at_path":
                path = params.get("path", "")
                response["result"] = self.get_browser_items_at_path(path)
            else:
                response["status"] = "error"
                response["message"] = "Unknown command: " + command_type
        except Exception as e:
            self.log_message("Error processing command: " + str(e))
            self.log_message(traceback.format_exc())
            response["status"] = "error"
            response["message"] = str(e)
        
        return response
    
    # Command implementations
    
    def _get_session_info(self):
        """Get information about the current session"""
        try:
            result = {
                "tempo": self._song.tempo,
                "signature_numerator": self._song.signature_numerator,
                "signature_denominator": self._song.signature_denominator,
                "track_count": len(self._song.tracks),
                "return_track_count": len(self._song.return_tracks),
                "master_track": {
                    "name": "Master",
                    "volume": self._song.master_track.mixer_device.volume.value,
                    "panning": self._song.master_track.mixer_device.panning.value
                }
            }
            result.update(self._scale_fields(self._song))
            return result
        except Exception as e:
            self.log_message("Error getting session info: " + str(e))
            raise
    
    def _get_track_info(self, track_index):
        """Get information about a track"""
        try:
            track = self._get_track(track_index)
            
            # Get clip slots (master and return tracks have none)
            clip_slots = []
            for slot_index, slot in enumerate(self._safe(track, "clip_slots", []) or []):
                clip_info = None
                if slot.has_clip:
                    clip = slot.clip
                    clip_info = {
                        "name": clip.name,
                        "length": clip.length,
                        "is_playing": clip.is_playing,
                        "is_recording": clip.is_recording
                    }
                    clip_info.update(self._color_fields(clip))
                
                clip_slots.append({
                    "index": slot_index,
                    "has_clip": slot.has_clip,
                    "clip": clip_info
                })
            
            # Get devices
            devices = []
            for device_index, device in enumerate(track.devices):
                devices.append({
                    "index": device_index,
                    "name": device.name,
                    "class_name": device.class_name,
                    "type": self._get_device_type(device)
                })
            
            # Sends (regular tracks only; the master track has none)
            sends = []
            try:
                for send_index, send in enumerate(track.mixer_device.sends):
                    sends.append({
                        "index": send_index,
                        "name": send.name,
                        "value": send.value,
                        "display_value": self._param_str(send)
                    })
            except Exception:
                pass

            volume = track.mixer_device.volume
            panning = track.mixer_device.panning

            result = {
                "index": track_index,
                "name": track.name,
                "is_audio_track": bool(self._safe(track, "has_audio_input", False)),
                "is_midi_track": bool(self._safe(track, "has_midi_input", False)),
                "is_group_track": bool(self._safe(track, "is_foldable", False)),
                "mute": self._safe(track, "mute"),
                "solo": self._safe(track, "solo"),
                "arm": self._safe(track, "arm"),
                "volume": volume.value,
                "volume_db": self._param_str(volume),
                "panning": panning.value,
                "panning_display": self._param_str(panning),
                "sends": sends,
                "clip_slots": clip_slots,
                "devices": devices
            }
            result.update(self._color_fields(track))
            return result
        except Exception as e:
            self.log_message("Error getting track info: " + str(e))
            raise

    def _get_track_output_meter(self, track_index, duration_ms=2000, interval_ms=25):
        """Observe a track's output meter over a window and return the peak seen.

        IMPORTANT — what this value is: Live's output_meter_* properties report the
        *meter deflection*, not the signal level (see the Live Object Model docs).
        The mapping from deflection to dBFS is Live's own meter warping, so
        20*log10(deflection) is NOT dBFS. `peak_db` below is that naive conversion
        and is kept only for backwards compatibility — treat it as an arbitrary
        scale. For absolute levels, read Live's own peak-hold display.

        Sampling: prefers listeners (`add_output_meter_left_listener`), so every
        update Live pushes is captured. Polling from the socket thread only manages
        ~10 Hz, which misses transient peaks and — measured on a techno mix —
        produced readings inconsistent enough to invert the ranking of two scenes
        whose true peaks differed by 0.4 dB. `sampling` in the result says which
        path ran; `samples` counts meter updates seen (listener) or polls done.

        Supports master (-1) and return tracks (-2, -3, ...). For MIDI tracks we
        also watch output_meter_level (mono signal indicator).
        """
        try:
            track = self._get_track(track_index)
            # Clamp sane bounds so a runaway call cannot block the socket thread
            duration_ms = max(50, min(int(duration_ms), 30000))
            interval_ms = max(5, min(int(interval_ms), 500))
            interval_s = interval_ms / 1000.0
            duration_s = duration_ms / 1000.0

            is_midi = bool(getattr(track, "has_midi_input", False))
            has_lr = hasattr(track, "output_meter_left") and hasattr(track, "output_meter_right")

            # peaks[0..2] = left, right, level; peaks[3] = update count.
            # A list keeps the callbacks free of Python 2 `nonlocal`.
            peaks = [0.0, 0.0, 0.0, 0]

            def watch(slot, attr):
                def _cb():
                    try:
                        v = float(getattr(track, attr))
                    except Exception:
                        return
                    if v > peaks[slot]:
                        peaks[slot] = v
                    peaks[3] += 1
                return _cb

            wanted = []
            if has_lr:
                wanted.append((0, "output_meter_left"))
                wanted.append((1, "output_meter_right"))
            if is_midi and hasattr(track, "output_meter_level"):
                wanted.append((2, "output_meter_level"))

            attached = []
            for slot, attr in wanted:
                cb = watch(slot, attr)
                try:
                    getattr(track, "add_" + attr + "_listener")(cb)
                    attached.append((attr, cb))
                except Exception:
                    pass

            if attached:
                sampling = "listener"
                time.sleep(duration_s)
                for attr, cb in attached:
                    try:
                        getattr(track, "remove_" + attr + "_listener")(cb)
                    except Exception:
                        pass
            else:
                # No listeners available: fall back to the old polling path.
                sampling = "poll"
                end_time = time.time() + duration_s
                while time.time() < end_time:
                    for slot, attr in wanted:
                        try:
                            v = float(getattr(track, attr))
                        except Exception:
                            continue
                        if v > peaks[slot]:
                            peaks[slot] = v
                    peaks[3] += 1
                    time.sleep(interval_s)

            peak_left, peak_right, peak_level, samples = peaks[0], peaks[1], peaks[2], peaks[3]

            peak_lin = max(peak_left, peak_right, peak_level)
            # Use -120 dB as the noise-floor sentinel so the value stays JSON-safe
            # (json strict mode chokes on -Infinity). -120 dB is well below anything audible.
            if peak_lin > 0.0:
                import math
                peak_db = 20.0 * math.log10(peak_lin)
            else:
                peak_db = -120.0

            return {
                "track_index": track_index,
                "track_name": track.name,
                "is_midi": is_midi,
                "sampling": sampling,
                "peak_left": peak_left,
                "peak_right": peak_right,
                "peak_level": peak_level,
                "peak_linear": peak_lin,
                "peak_db": peak_db,
                "samples": samples,
                "duration_ms": duration_ms,
                "interval_ms": interval_ms,
            }
        except Exception as e:
            self.log_message("Error polling output meter: " + str(e))
            raise

    @staticmethod
    def _safe(obj, name, default=None):
        """Read an attribute that Live may refuse for this track kind.

        Live raises its own exception (not AttributeError) from properties that
        don't apply -- e.g. `arm` on a group/return/main track raises
        "Main and Return Tracks have no 'Arm' state!" -- so getattr's default
        does not cover it.
        """
        try:
            return getattr(obj, name)
        except Exception:
            return default

    @staticmethod
    def _param_str(param):
        """Live's own display text for a parameter's current value (e.g. '-12.0 dB').

        Returns None if the parameter has no string representation.
        """
        try:
            return str(param.str_for_value(param.value))
        except Exception:
            return None

    @classmethod
    def _color_fields(cls, obj):
        """color (0xRRGGBB) and color_index (0-69) as Live reports them, None if refused."""
        return {"color": cls._safe(obj, "color"), "color_index": cls._safe(obj, "color_index")}

    @classmethod
    def _scale_fields(cls, obj):
        """Live 12 scale of a Song (or Clip, where exposed). All None before Live 12."""
        root = cls._safe(obj, "root_note")
        return {
            "root_note": root,
            "root_note_name": NOTE_NAMES[root] if isinstance(root, int) and 0 <= root < 12 else None,
            "scale_name": cls._safe(obj, "scale_name"),
            "scale_mode": cls._safe(obj, "scale_mode"),
        }

    def _set_song_scale(self, root_note=None, scale_name=None, scale_mode=None):
        """Set the song's root note (0-11), scale name and/or scale mode (Live 12+)."""
        try:
            if self._safe(self._song, "scale_name") is None:
                raise Exception("Song scale needs Live 12 or later")
            if root_note is not None:
                if isinstance(root_note, bool) or not isinstance(root_note, int) or not 0 <= root_note <= 11:
                    raise ValueError("root_note must be an integer 0-11, got {0!r}".format(root_note))
                self._song.root_note = root_note
            if scale_name is not None:
                self._song.scale_name = str(scale_name)
            if scale_mode is not None:
                self._song.scale_mode = bool(scale_mode)
            return self._scale_fields(self._song)
        except Exception as e:
            self.log_message("Error setting song scale: " + str(e))
            raise

    def _apply_color(self, obj, color_index, rgb):
        """Set exactly one of color_index / rgb, then read both back: Live snaps
        arbitrary RGB to its nearest palette entry, so the read-back is the truth."""
        if (color_index is None) == (rgb is None):
            raise ValueError("Pass exactly one of color_index or rgb")
        if color_index is not None:
            if isinstance(color_index, bool) or not isinstance(color_index, int) or not 0 <= color_index <= 69:
                raise ValueError("color_index must be an integer 0-69, got {0!r}".format(color_index))
            obj.color_index = color_index
        else:
            if isinstance(rgb, bool) or not isinstance(rgb, int) or not 0 <= rgb <= 0xFFFFFF:
                raise ValueError("rgb must be an integer 0x000000-0xFFFFFF, got {0!r}".format(rgb))
            obj.color = rgb
        return self._color_fields(obj)

    def _set_clip_color(self, track_index, clip_index, color_index=None, rgb=None):
        """Color a session clip by palette index or RGB."""
        try:
            track = self._get_track(track_index)
            clip_slots = self._safe(track, "clip_slots", []) or []
            if clip_index < 0 or clip_index >= len(clip_slots):
                raise IndexError("Clip index out of range")
            if not clip_slots[clip_index].has_clip:
                raise Exception("No clip in slot")
            clip = clip_slots[clip_index].clip
            result = {"track_index": track_index, "clip_index": clip_index, "clip_name": clip.name}
            result.update(self._apply_color(clip, color_index, rgb))
            return result
        except Exception as e:
            self.log_message("Error setting clip color: " + str(e))
            raise

    def _set_track_color(self, track_index, color_index=None, rgb=None):
        """Color a track (-1 master, -2/-3 returns) by palette index or RGB."""
        try:
            track = self._get_track(track_index)
            result = {"track_index": track_index, "track_name": track.name}
            result.update(self._apply_color(track, color_index, rgb))
            return result
        except Exception as e:
            self.log_message("Error setting track color: " + str(e))
            raise

    @staticmethod
    def _index_in(items, obj):
        """Position of a Live object in a Live list, by equality (wrappers are not identical)."""
        for i, item in enumerate(items):
            if item == obj:
                return i
        return None

    def _track_index_of(self, track):
        """Project convention: 0+ tracks, -1 master, -2 - i for return track i."""
        index = self._index_in(self._song.tracks, track)
        if index is not None:
            return index
        index = self._index_in(self._song.return_tracks, track)
        if index is not None:
            return -2 - index
        if track == self._song.master_track:
            return -1
        return None

    def _describe_clip_slot(self, slot):
        track = slot.canonical_parent
        return {
            "track_index": self._track_index_of(track),
            "clip_index": self._index_in(track.clip_slots, slot),
            "has_clip": slot.has_clip,
            "clip_name": slot.clip.name if slot.has_clip else None,
        }

    def _describe_clip(self, clip):
        info = {"name": clip.name}
        try:
            parent = clip.canonical_parent
            if self._safe(clip, "is_arrangement_clip", False):
                info.update({
                    "view": "arrangement",
                    "track_index": self._track_index_of(parent),
                    "arrangement_clip_index": self._index_in(parent.arrangement_clips, clip),
                    "start_time": clip.start_time,
                })
            else:
                slot = self._describe_clip_slot(parent)
                info.update({"view": "session", "track_index": slot["track_index"],
                             "clip_index": slot["clip_index"]})
        except Exception as e:
            self.log_message("Could not locate detail clip: " + str(e))
        return info

    def _get_selected_context(self):
        """What the user has selected in Live. Each part is None when Live has
        nothing selected there or cannot resolve it, never an error."""
        view = self._song.view
        context = {
            "selected_track": None,
            "selected_scene": None,
            "highlighted_clip_slot": None,
            "detail_clip": None,
            "selected_device": None,
            "current_song_time": self._safe(self._song, "current_song_time"),
            "is_playing": self._safe(self._song, "is_playing"),
        }
        track = self._safe(view, "selected_track")
        if track is not None:
            context["selected_track"] = {"index": self._track_index_of(track), "name": track.name}
            device = self._safe(self._safe(track, "view"), "selected_device")
            if device is not None:
                context["selected_device"] = {"index": self._index_in(track.devices, device), "name": device.name}
        scene = self._safe(view, "selected_scene")
        if scene is not None:
            context["selected_scene"] = {"index": self._index_in(self._song.scenes, scene), "name": scene.name}
        slot = self._safe(view, "highlighted_clip_slot")
        if slot is not None:
            try:
                context["highlighted_clip_slot"] = self._describe_clip_slot(slot)
            except Exception as e:
                self.log_message("Could not locate highlighted clip slot: " + str(e))
        clip = self._safe(view, "detail_clip")
        if clip is not None:
            context["detail_clip"] = self._describe_clip(clip)
        return context

    def _get_track(self, track_index):
        """Get a track by index. Use -1 for master track, -2/-3/etc for return tracks."""
        if track_index == -1:
            return self._song.master_track
        elif track_index < -1:
            return_index = -(track_index + 2)  # -2 -> 0, -3 -> 1
            if return_index < 0 or return_index >= len(self._song.return_tracks):
                raise IndexError("Return track index out of range")
            return self._song.return_tracks[return_index]
        else:
            if track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            return self._song.tracks[track_index]

    def _set_track_volume(self, track_index, volume):
        """Set a track's volume using a normalized value (0.0 to 1.0)"""
        try:
            track = self._get_track(track_index)
            if volume < 0.0 or volume > 1.0:
                raise ValueError("Volume must be between 0.0 and 1.0")
            vol_param = track.mixer_device.volume
            actual_value = vol_param.min + volume * (vol_param.max - vol_param.min)
            vol_param.value = actual_value
            return {
                "track_name": track.name,
                "volume": vol_param.value,
                "volume_db": self._param_str(vol_param),
                "normalized_volume": volume
            }
        except Exception as e:
            self.log_message("Error setting track volume: " + str(e))
            raise

    def _set_track_panning(self, track_index, panning):
        """Set a track's panning using a normalized value (0.0 to 1.0, 0.5 = center)"""
        try:
            track = self._get_track(track_index)
            if panning < 0.0 or panning > 1.0:
                raise ValueError("Panning must be between 0.0 and 1.0")
            pan_param = track.mixer_device.panning
            actual_value = pan_param.min + panning * (pan_param.max - pan_param.min)
            pan_param.value = actual_value
            return {
                "track_name": track.name,
                "panning": pan_param.value,
                "normalized_panning": panning
            }
        except Exception as e:
            self.log_message("Error setting track panning: " + str(e))
            raise

    def _get_arrangement_info(self):
        """Get current arrangement state"""
        try:
            return {
                "current_song_time": self._song.current_song_time,
                "is_playing": self._song.is_playing,
                "record_mode": self._song.record_mode,
                "arrangement_overdub": self._song.arrangement_overdub,
                "back_to_arranger": self._song.back_to_arranger,
                "loop": self._song.loop,
                "loop_start": self._song.loop_start,
                "loop_length": self._song.loop_length,
                "tempo": self._song.tempo,
                "scene_count": len(self._song.scenes),
                "song_length": self._song.song_length
            }
        except Exception as e:
            self.log_message("Error getting arrangement info: " + str(e))
            raise

    def _get_locators(self):
        """List all arrangement locators (cue points), sorted by time"""
        try:
            return {
                "locators": [
                    {"time": cp.time, "name": cp.name}
                    for cp in sorted(self._song.cue_points, key=lambda cp: cp.time)
                ]
            }
        except Exception as e:
            self.log_message("Error getting locators: " + str(e))
            raise

    def _find_cue_point(self, time, tolerance=0.1):
        for cp in self._song.cue_points:
            if abs(cp.time - time) < tolerance:
                return cp
        return None

    def _ensure_cue_at_current_time(self, name):
        """Create a cue point at current_song_time if none exists there yet.
        Does NOT rename it - renaming a just-created cue point in the same
        command intermittently fails ("can't set attribute"), the same class
        of engine-lag bug as current_song_time. Rename separately via
        _rename_cue_at_current_time in a follow-up command."""
        try:
            pos = self._song.current_song_time
            cp = self._find_cue_point(pos)
            if cp is None:
                self._song.set_or_delete_cue()
            return self._get_locators()
        except Exception as e:
            self.log_message("Error ensuring cue: " + str(e))
            raise

    def _rename_cue_at_current_time(self, name):
        """Rename the cue point at current_song_time, if one exists there.
        Must run as its own command, after the cue was created by a prior
        ensure_cue_at_current_time call - see its docstring."""
        try:
            pos = self._song.current_song_time
            cp = self._find_cue_point(pos)
            if cp is None or not name:
                return self._get_locators()
            try:
                cp.name = name
            except AttributeError as e:
                self.log_message("cp.name assignment failed: " + str(e))
                self.log_message("type(cp): " + str(type(cp)))
                self.log_message("dir(cp): " + str(dir(cp)))
                if hasattr(cp, "set_name"):
                    cp.set_name(name)
                    self.log_message("Renamed via cp.set_name() instead")
                else:
                    raise
            return self._get_locators()
        except Exception as e:
            self.log_message("Error renaming cue: " + str(e))
            raise

    def _remove_cue_at_current_time(self):
        """Delete the cue point at current_song_time, if one exists there.
        Must run as its own command - see _ensure_cue_at_current_time."""
        try:
            pos = self._song.current_song_time
            cp = self._find_cue_point(pos)
            if cp is not None:
                self._song.set_or_delete_cue()
            return self._get_locators()
        except Exception as e:
            self.log_message("Error removing cue: " + str(e))
            raise

    def _fire_scene(self, scene_index):
        """Fire all clips in a scene"""
        try:
            if scene_index < 0 or scene_index >= len(self._song.scenes):
                raise IndexError("Scene index out of range (0-{0})".format(len(self._song.scenes) - 1))
            scene = self._song.scenes[scene_index]
            scene.fire()
            return {
                "scene_index": scene_index,
                "scene_name": scene.name,
                "fired": True
            }
        except Exception as e:
            self.log_message("Error firing scene: " + str(e))
            raise

    def _set_song_time(self, time):
        """Set the current song time (arrangement position) in beats.
        Retries up to 5 times if the position doesn't land correctly."""
        try:
            target = max(0.0, time)
            for attempt in range(5):
                self._song.current_song_time = target
                actual = self._song.current_song_time
                if abs(actual - target) < 0.5:
                    break
                self.log_message("set_song_time attempt {0}: wanted {1}, got {2}".format(
                    attempt + 1, target, actual))
            return {
                "current_song_time": self._song.current_song_time
            }
        except Exception as e:
            self.log_message("Error setting song time: " + str(e))
            raise

    def _set_record_mode(self, on):
        """Enable or disable arrangement recording"""
        try:
            self._song.record_mode = 1 if on else 0
            return {
                "record_mode": self._song.record_mode
            }
        except Exception as e:
            self.log_message("Error setting record mode: " + str(e))
            raise

    def _set_arrangement_overdub(self, on):
        """Enable or disable arrangement overdub"""
        try:
            self._song.arrangement_overdub = 1 if on else 0
            return {
                "arrangement_overdub": self._song.arrangement_overdub
            }
        except Exception as e:
            self.log_message("Error setting arrangement overdub: " + str(e))
            raise

    def _set_back_to_arranger(self):
        """Hand playback back to the arrangement (the Back to Arrangement button).

        Song.back_to_arranger reads True while session clips (or a stop-all-clips)
        override the arrangement; writing False is the button press. Writing True
        does nothing useful, and leaves every stopped track silent."""
        try:
            self._song.back_to_arranger = False
            return {
                "back_to_arranger": self._song.back_to_arranger
            }
        except Exception as e:
            self.log_message("Error setting back to arranger: " + str(e))
            raise

    def _set_arrangement_loop(self, on, start, length):
        """Set arrangement loop on/off, start position and length in beats"""
        try:
            self._song.loop = on
            if start is not None:
                self._song.loop_start = max(0.0, start)
            if length is not None:
                self._song.loop_length = max(0.0, length)
            return {
                "loop": self._song.loop,
                "loop_start": self._song.loop_start,
                "loop_length": self._song.loop_length
            }
        except Exception as e:
            self.log_message("Error setting arrangement loop: " + str(e))
            raise

    def _set_track_mute(self, track_index, mute):
        """Mute or unmute a track"""
        try:
            track = self._get_track(track_index)
            track.mute = mute
            return {
                "track_name": track.name,
                "mute": track.mute
            }
        except Exception as e:
            self.log_message("Error setting track mute: " + str(e))
            raise

    def _set_track_solo(self, track_index, solo):
        """Solo or unsolo a track"""
        try:
            track = self._get_track(track_index)
            track.solo = solo
            return {
                "track_name": track.name,
                "solo": track.solo
            }
        except Exception as e:
            self.log_message("Error setting track solo: " + str(e))
            raise

    def _delete_clip(self, track_index, clip_index):
        """Delete a clip from a clip slot"""
        try:
            track = self._get_track(track_index)
            if clip_index < 0 or clip_index >= len(track.clip_slots):
                raise IndexError("Clip index out of range")
            clip_slot = track.clip_slots[clip_index]
            if not clip_slot.has_clip:
                raise ValueError("No clip in slot {0}".format(clip_index))
            clip_slot.delete_clip()
            return {
                "track_name": track.name,
                "clip_index": clip_index,
                "deleted": True
            }
        except Exception as e:
            self.log_message("Error deleting clip: " + str(e))
            raise

    def _duplicate_clip(self, track_index, clip_index, target_index):
        """Duplicate a clip to another slot"""
        try:
            track = self._get_track(track_index)
            if clip_index < 0 or clip_index >= len(track.clip_slots):
                raise IndexError("Source clip index out of range")
            if not track.clip_slots[clip_index].has_clip:
                raise ValueError("No clip in source slot {0}".format(clip_index))
            if target_index < 0:
                # Find next empty slot
                target_index = -1
                for i in range(len(track.clip_slots)):
                    if not track.clip_slots[i].has_clip:
                        target_index = i
                        break
                if target_index < 0:
                    raise ValueError("No empty clip slots available")
            if target_index >= len(track.clip_slots):
                raise IndexError("Target clip index out of range")
            if track.clip_slots[target_index].has_clip:
                raise ValueError("Target slot {0} already has a clip".format(target_index))
            track.clip_slots[clip_index].duplicate_clip_to(track.clip_slots[target_index])
            return {
                "track_name": track.name,
                "source_index": clip_index,
                "target_index": target_index,
                "duplicated": True
            }
        except Exception as e:
            self.log_message("Error duplicating clip: " + str(e))
            raise

    def _create_scene(self, index):
        """Create a new scene at the specified index"""
        try:
            if index < 0:
                index = len(self._song.scenes)
            scene = self._song.create_scene(index)
            return {
                "scene_index": index,
                "scene_count": len(self._song.scenes)
            }
        except Exception as e:
            self.log_message("Error creating scene: " + str(e))
            raise

    def _set_scene_name(self, scene_index, name):
        """Set a scene's name"""
        try:
            if scene_index < 0 or scene_index >= len(self._song.scenes):
                raise IndexError("Scene index out of range")
            self._song.scenes[scene_index].name = name
            return {
                "scene_index": scene_index,
                "name": self._song.scenes[scene_index].name
            }
        except Exception as e:
            self.log_message("Error setting scene name: " + str(e))
            raise

    def _create_audio_track(self, index):
        """Create a new audio track at the specified index"""
        try:
            if index < 0:
                index = len(self._song.tracks)
            self._song.create_audio_track(index)
            track = self._song.tracks[index]
            return {
                "index": index,
                "name": track.name,
                "track_count": len(self._song.tracks)
            }
        except Exception as e:
            self.log_message("Error creating audio track: " + str(e))
            raise

    def _delete_track(self, track_index):
        """Delete a track"""
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            track_name = self._song.tracks[track_index].name
            self._song.delete_track(track_index)
            return {
                "deleted_track": track_name,
                "track_count": len(self._song.tracks)
            }
        except Exception as e:
            self.log_message("Error deleting track: " + str(e))
            raise

    def _get_arrangement_clips(self, track_index):
        """Get arrangement clips for a track"""
        try:
            track = self._get_track(track_index)
            clips = []
            if hasattr(track, 'arrangement_clips'):
                for clip in track.arrangement_clips:
                    is_audio = clip.is_audio_clip if hasattr(clip, 'is_audio_clip') else False
                    clip_info = {
                        "name": clip.name,
                        "start_time": clip.start_time if hasattr(clip, 'start_time') else 0,
                        "end_time": clip.end_time if hasattr(clip, 'end_time') else 0,
                        "length": clip.length,
                        "is_midi_clip": clip.is_midi_clip if hasattr(clip, 'is_midi_clip') else False,
                        "is_audio_clip": is_audio,
                    }
                    clip_info.update(self._color_fields(clip))
                    if is_audio and hasattr(clip, 'file_path'):
                        clip_info["file_path"] = clip.file_path
                    clips.append(clip_info)
            return {
                "track_index": track_index,
                "track_name": track.name,
                "arrangement_clip_count": len(clips),
                "clips": clips
            }
        except Exception as e:
            self.log_message("Error getting arrangement clips: " + str(e))
            raise

    def _get_full_arrangement(self):
        """Get arrangement clips for all tracks at once"""
        try:
            tracks_data = []
            all_tracks = list(self._song.tracks)
            for i, track in enumerate(all_tracks):
                clips = []
                if hasattr(track, 'arrangement_clips'):
                    for clip in track.arrangement_clips:
                        is_audio = clip.is_audio_clip if hasattr(clip, 'is_audio_clip') else False
                        clip_info = {
                            "name": clip.name,
                            "start_time": clip.start_time if hasattr(clip, 'start_time') else 0,
                            "end_time": clip.end_time if hasattr(clip, 'end_time') else 0,
                            "length": clip.length,
                            "is_midi_clip": clip.is_midi_clip if hasattr(clip, 'is_midi_clip') else False,
                            "is_audio_clip": is_audio,
                        }
                        clip_info.update(self._color_fields(clip))
                        if is_audio and hasattr(clip, 'file_path'):
                            clip_info["file_path"] = clip.file_path
                        clips.append(clip_info)
                if clips:
                    tracks_data.append({
                        "track_index": i,
                        "track_name": track.name,
                        "clips": clips
                    })

            # Scene info
            scenes = []
            for i, scene in enumerate(self._song.scenes):
                scenes.append({"index": i, "name": scene.name})

            return {
                "tempo": self._song.tempo,
                "time_signature": "{0}/{1}".format(
                    self._song.signature_numerator,
                    self._song.signature_denominator),
                "song_length": self._song.song_length,
                "tracks_with_clips": tracks_data,
                "scenes": scenes
            }
        except Exception as e:
            self.log_message("Error getting full arrangement: " + str(e))
            raise

    def _delete_scene(self, scene_index):
        """Delete a scene"""
        try:
            if scene_index < 0 or scene_index >= len(self._song.scenes):
                raise IndexError("Scene index out of range")
            scene_name = self._song.scenes[scene_index].name
            self._song.delete_scene(scene_index)
            return {
                "deleted_scene": scene_name,
                "scene_count": len(self._song.scenes)
            }
        except Exception as e:
            self.log_message("Error deleting scene: " + str(e))
            raise

    def _record_arrangement(self, sections, start_time=0.0):
        """Record session clips into arrangement by firing scenes at timed intervals.
        sections: list of {"scene_index": int, "bars": int}
        start_time: arrangement position (in beats) to begin recording from. Default 0.

        Uses polling with fire-and-forget scene fires (no round-trip wait).
        clip_trigger_quantization=4 (1 Bar) snaps fires to bar boundaries.
        Fires scene 2 beats before target so quantization lands on the right bar."""
        import time as time_module

        tempo = self._song.tempo
        beats_per_bar = self._song.signature_numerator
        seconds_per_beat = 60.0 / tempo

        result_holder = {"result": None, "error": None, "done": False}
        saved_quantization = [0]
        cancelled = [False]

        def do_on_main(fn):
            """Execute fn on main thread and wait for completion."""
            done_event = threading.Event()
            error_holder = [None]
            def task():
                try:
                    fn()
                except Exception as e:
                    error_holder[0] = e
                done_event.set()
            self.schedule_message(0, task)
            done_event.wait(timeout=5.0)
            if error_holder[0]:
                raise error_holder[0]

        def fire_and_forget(fn):
            """Schedule fn on main thread without waiting. For time-critical fires."""
            def guarded():
                if not cancelled[0]:
                    fn()
            self.schedule_message(0, guarded)

        def recording_thread():
            try:
                # Save and set clip trigger quantization to 1 Bar
                def set_quantization():
                    saved_quantization[0] = self._song.clip_trigger_quantization
                    self._song.clip_trigger_quantization = 4  # 1 Bar
                do_on_main(set_quantization)

                # Disarm all tracks to prevent stray MIDI recording
                def disarm_all():
                    for track in self._song.tracks:
                        if track.can_be_armed and track.arm:
                            track.arm = False
                do_on_main(disarm_all)

                # Stop playback and prepare
                do_on_main(lambda: self._song.stop_playing() if self._song.is_playing else None)
                time_module.sleep(0.1)
                do_on_main(lambda: setattr(self._song, 'back_to_arranger', False))
                time_module.sleep(0.05)

                # Seek to start_time
                def seek_start():
                    self._song.current_song_time = start_time
                    for _ in range(5):
                        if abs(self._song.current_song_time - start_time) < 0.5:
                            break
                        self._song.current_song_time = start_time
                do_on_main(seek_start)
                time_module.sleep(0.05)

                # Enable recording
                do_on_main(lambda: setattr(self._song, 'record_mode', 1))
                time_module.sleep(0.05)

                total_bars = 0
                recorded_sections = []
                scene_count = len(self._song.scenes)

                for i, section in enumerate(sections):
                    si = section.get("scene_index", 0)
                    bars = section.get("bars", 8)

                    if si < 0 or si >= scene_count:
                        self.log_message("Skipping invalid scene index: {0}".format(si))
                        continue

                    # Fire this scene
                    scene_name = [""]
                    if i == 0:
                        # First scene: fire immediately
                        def fire_first(idx=si):
                            self._song.scenes[idx].fire()
                            scene_name[0] = self._song.scenes[idx].name
                        do_on_main(fire_first)
                    else:
                        # Already fired by previous iteration, just get name
                        def get_name(idx=si):
                            scene_name[0] = self._song.scenes[idx].name
                        do_on_main(get_name)

                    self.log_message("Recording section {0}: scene {1} ({2}) for {3} bars".format(
                        i + 1, si, scene_name[0], bars))

                    target_beat = start_time + (total_bars + bars) * beats_per_bar
                    next_section = sections[i + 1] if i + 1 < len(sections) else None
                    next_fired = [False]

                    # Fire next scene 2 beats before target.
                    # With 1-bar quantization, this is within the last bar before
                    # the target boundary, so it snaps to the target beat.
                    # Use fire_and_forget (no round-trip wait) to minimize latency.
                    fire_beat = target_beat - 2.0 if next_section else None

                    while True:
                        # Read current time — need do_on_main for this
                        current_holder = [0.0]
                        def get_time():
                            current_holder[0] = self._song.current_song_time
                        do_on_main(get_time)
                        current = current_holder[0]

                        # Fire next scene (fire-and-forget, no waiting)
                        if fire_beat is not None and not next_fired[0] and current >= fire_beat:
                            next_si = next_section.get("scene_index", 0)
                            def fire_next(idx=next_si):
                                self._song.scenes[idx].fire()
                            fire_and_forget(fire_next)
                            next_fired[0] = True
                            self.log_message("Fired next scene {0} at beat {1:.1f} (target {2})".format(
                                next_si, current, target_beat))

                        if current >= target_beat - 0.5:
                            break

                        remaining_seconds = (target_beat - current) * seconds_per_beat
                        if remaining_seconds > 2.0:
                            time_module.sleep(remaining_seconds - 1.5)
                        else:
                            time_module.sleep(0.02)

                    recorded_sections.append({
                        "scene_index": si,
                        "scene_name": scene_name[0],
                        "bars": bars,
                        "start_bar": total_bars + 1,
                        "end_bar": total_bars + bars
                    })
                    total_bars += bars

                # Stop recording
                do_on_main(lambda: setattr(self._song, 'record_mode', 0))
                time_module.sleep(0.05)
                do_on_main(lambda: self._song.stop_playing())
                time_module.sleep(0.1)

                # Restore quantization and return to arrangement
                def cleanup():
                    self._song.clip_trigger_quantization = saved_quantization[0]
                    self._song.stop_all_clips()
                    self._song.back_to_arranger = False
                    self._song.current_song_time = 0.0
                do_on_main(cleanup)

                result_holder["result"] = {
                    "total_bars": total_bars,
                    "total_beats": total_bars * beats_per_bar,
                    "sections": recorded_sections,
                    "tempo": tempo
                }
            except Exception as e:
                cancelled[0] = True
                try:
                    do_on_main(lambda: setattr(self._song, 'record_mode', 0))
                    do_on_main(lambda: self._song.stop_playing())
                    do_on_main(lambda: setattr(self._song, 'clip_trigger_quantization', saved_quantization[0]))
                except:
                    pass
                self.log_message("Error recording arrangement: " + str(e))
                result_holder["error"] = e
            finally:
                result_holder["done"] = True

        rec_thread = threading.Thread(target=recording_thread)
        rec_thread.daemon = True
        rec_thread.start()

        total_duration = sum(s.get("bars", 8) for s in sections) * beats_per_bar * seconds_per_beat
        rec_thread.join(timeout=total_duration + 30)

        if result_holder["error"]:
            raise result_holder["error"]
        if not result_holder["done"]:
            raise Exception("Recording timed out")
        return result_holder["result"]

    def _delete_device(self, track_index, device_index):
        """Delete a device from a track"""
        try:
            track = self._get_track(track_index)
            if device_index < 0 or device_index >= len(track.devices):
                raise IndexError("Device index out of range")
            device_name = track.devices[device_index].name
            track.delete_device(device_index)
            return {
                "deleted_device": device_name,
                "device_count": len(track.devices)
            }
        except Exception as e:
            self.log_message("Error deleting device: " + str(e))
            raise

    def _duplicate_track(self, track_index):
        """Duplicate a track"""
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            track_name = self._song.tracks[track_index].name
            self._song.duplicate_track(track_index)
            new_track = self._song.tracks[track_index + 1]
            return {
                "original_track": track_name,
                "new_track_index": track_index + 1,
                "new_track_name": new_track.name,
                "track_count": len(self._song.tracks)
            }
        except Exception as e:
            self.log_message("Error duplicating track: " + str(e))
            raise

    def _set_clip_loop(self, track_index, clip_index, loop_start, loop_end, looping):
        """Set clip loop settings"""
        try:
            track = self._song.tracks[track_index]
            clip_slot = track.clip_slots[clip_index]
            if not clip_slot.has_clip:
                raise Exception("No clip in slot")
            clip = clip_slot.clip
            if looping is not None:
                clip.looping = bool(looping)
            if loop_start is not None:
                clip.loop_start = float(loop_start)
            if loop_end is not None:
                clip.loop_end = float(loop_end)
            return {
                "looping": clip.looping,
                "loop_start": clip.loop_start,
                "loop_end": clip.loop_end,
                "length": clip.length
            }
        except Exception as e:
            self.log_message("Error setting clip loop: " + str(e))
            raise

    def _get_clip_notes(self, track_index, clip_index):
        """Get all notes from a MIDI clip"""
        try:
            track = self._song.tracks[track_index]
            if clip_index < 0 or clip_index >= len(track.clip_slots):
                raise IndexError("Clip index out of range")
            clip_slot = track.clip_slots[clip_index]
            if not clip_slot.has_clip:
                raise Exception("No clip in slot")
            clip = clip_slot.clip
            if not clip.is_midi_clip:
                raise Exception("Not a MIDI clip")
            notes = clip.get_notes_extended(from_pitch=0, pitch_span=128, from_time=0, time_span=clip.length)
            note_list = []
            for note in notes:
                note_list.append({
                    "pitch": note.pitch,
                    "start_time": note.start_time,
                    "duration": note.duration,
                    "velocity": note.velocity,
                    "mute": note.mute
                })
            result = {
                "track_index": track_index,
                "clip_index": clip_index,
                "clip_name": clip.name,
                "length": clip.length,
                "note_count": len(note_list),
                "notes": note_list
            }
            scale = self._scale_fields(clip)
            if scale["scale_name"] is not None:
                result.update(scale)
            return result
        except Exception as e:
            self.log_message("Error getting clip notes: " + str(e))
            raise

    def _get_arrangement_clip_notes(self, track_index, arrangement_clip_index):
        """Get all notes from a MIDI clip in the arrangement view (by index in track.arrangement_clips)."""
        try:
            track = self._song.tracks[track_index]
            if not hasattr(track, 'arrangement_clips'):
                raise Exception("Track has no arrangement_clips")
            clips = list(track.arrangement_clips)
            if arrangement_clip_index < 0 or arrangement_clip_index >= len(clips):
                raise IndexError("Arrangement clip index out of range")
            clip = clips[arrangement_clip_index]
            if not clip.is_midi_clip:
                raise Exception("Not a MIDI clip")
            notes = clip.get_notes_extended(from_pitch=0, pitch_span=128, from_time=0, time_span=clip.length)
            note_list = []
            for note in notes:
                note_list.append({
                    "pitch": note.pitch,
                    "start_time": note.start_time,
                    "duration": note.duration,
                    "velocity": note.velocity,
                    "mute": note.mute,
                })
            result = {
                "track_index": track_index,
                "arrangement_clip_index": arrangement_clip_index,
                "clip_name": clip.name,
                "start_time": float(clip.start_time) if hasattr(clip, 'start_time') else 0,
                "length": clip.length,
                "note_count": len(note_list),
                "notes": note_list,
            }
            scale = self._scale_fields(clip)
            if scale["scale_name"] is not None:
                result.update(scale)
            return result
        except Exception as e:
            self.log_message("Error getting arrangement clip notes: " + str(e))
            raise

    def _duplicate_clip_to_arrangement(self, track_index, clip_index, time, length=None):
        """Copy a session clip into the arrangement with Track.duplicate_clip_to_arrangement,
        which keeps everything the clip carries (warp, detune, envelopes, loop).

        Fills [time, time + length) with back-to-back copies of the clip's loop. A last
        partial copy is made by shortening the session clip's loop_end for the duration
        of the copy, then restoring it. length defaults to one loop.

        Audio clips: each copy lands with the clip's full arrangement length, not its
        loop length, and a partial copy is not trimmed. Back-to-back copies trim each
        other, but the last one can run past `length`; check with get_arrangement_clips.
        """
        try:
            track = self._song.tracks[track_index]
            slot = track.clip_slots[clip_index]
            if not slot.has_clip:
                raise Exception("No clip in track {0} slot {1}".format(track_index, clip_index))
            clip = slot.clip
            loop_len = float(clip.loop_end - clip.loop_start) if clip.looping else float(clip.length)
            start = float(time)
            end = start + (float(length) if length is not None else loop_len)
            placed = []
            pos = start
            while pos < end - 1e-6:
                remaining = end - pos
                if remaining >= loop_len - 1e-6:
                    track.duplicate_clip_to_arrangement(clip, pos)
                    placed.append([pos, pos + loop_len])
                    pos += loop_len
                else:
                    saved_loop_end = clip.loop_end
                    saved_end_marker = clip.end_marker
                    try:
                        if clip.looping:
                            clip.loop_end = clip.loop_start + remaining
                        clip.end_marker = clip.start_marker + remaining
                        track.duplicate_clip_to_arrangement(clip, pos)
                    finally:
                        if clip.looping:
                            clip.loop_end = saved_loop_end
                        clip.end_marker = saved_end_marker
                    placed.append([pos, end])
                    pos = end
            in_range = [[float(c.start_time), float(c.end_time)]
                        for c in track.arrangement_clips
                        if float(c.end_time) > start + 1e-6 and float(c.start_time) < end - 1e-6]
            return {"track_index": track_index, "clip_index": clip_index,
                    "loop_length": loop_len, "placed": placed, "arrangement_clips_in_range": in_range}
        except Exception as e:
            self.log_message("Error duplicating clip to arrangement: " + str(e))
            raise

    def _delete_arrangement_clip(self, track_index, arrangement_clip_index):
        """Delete an arrangement clip by track + index in track.arrangement_clips."""
        try:
            track = self._song.tracks[track_index]
            if not hasattr(track, 'arrangement_clips'):
                raise Exception("Track has no arrangement_clips")
            clips = list(track.arrangement_clips)
            if arrangement_clip_index < 0 or arrangement_clip_index >= len(clips):
                raise IndexError("Arrangement clip index out of range")
            clip = clips[arrangement_clip_index]
            start = float(clip.start_time) if hasattr(clip, 'start_time') else 0.0
            end = float(clip.end_time) if hasattr(clip, 'end_time') else start + clip.length
            # Live exposes Track.delete_clip(clip) on most versions; fall back to time range.
            if hasattr(track, 'delete_clip'):
                track.delete_clip(clip)
            elif hasattr(self._song, 'delete_arrangement_clip'):
                self._song.delete_arrangement_clip(track, start, end)
            else:
                raise Exception("No delete arrangement clip method available on this Live version")
            return {
                "track_index": track_index,
                "deleted_index": arrangement_clip_index,
                "remaining_count": len(track.arrangement_clips),
            }
        except Exception as e:
            self.log_message("Error deleting arrangement clip: " + str(e))
            raise

    def _set_track_arm(self, track_index, arm):
        """Set track arm state"""
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            track = self._song.tracks[track_index]
            if not track.can_be_armed:
                raise Exception("Track cannot be armed")
            track.arm = bool(arm)
            return {
                "track_index": track_index,
                "track_name": track.name,
                "arm": track.arm
            }
        except Exception as e:
            self.log_message("Error setting track arm: " + str(e))
            raise

    def _get_track_routing(self, track_index):
        """Current and available input/output routings of a track, by display name"""
        track = self._get_track(track_index)
        result = {"track_index": track_index, "track_name": track.name}
        for side in ("input", "output"):
            for part in ("type", "channel"):
                current = getattr(track, "{0}_routing_{1}".format(side, part))
                available = getattr(track, "available_{0}_routing_{1}s".format(side, part))
                result["{0}_routing_{1}".format(side, part)] = current.display_name if current is not None else None
                result["available_{0}_routing_{1}s".format(side, part)] = [r.display_name for r in available]
        return result

    @staticmethod
    def _routing_by_name(options, name, what):
        for option in options:
            if option.display_name.lower() == str(name).lower():
                return option
        raise ValueError("Unknown {0} '{1}'. Available: {2}".format(
            what, name, ", ".join(o.display_name for o in options)))

    def _set_track_input_routing(self, track_index, routing_type, routing_channel=None):
        """Set a track's input routing type (and optionally channel) by display name"""
        track = self._get_track(track_index)
        track.input_routing_type = self._routing_by_name(
            track.available_input_routing_types, routing_type, "input routing type")
        # The channel list depends on the type just set, so read it afterwards
        if routing_channel is not None:
            track.input_routing_channel = self._routing_by_name(
                track.available_input_routing_channels, routing_channel, "input routing channel")
        return self._get_track_routing(track_index)

    def _set_send_level(self, track_index, send_index, value):
        """Set send level for a track"""
        try:
            track = self._get_track(track_index)
            sends = track.mixer_device.sends
            if send_index < 0 or send_index >= len(sends):
                raise IndexError("Send index out of range (track has {0} sends)".format(len(sends)))
            send = sends[send_index]
            send.value = max(send.min, min(send.max, send.min + float(value) * (send.max - send.min)))
            return {
                "track_index": track_index,
                "track_name": track.name,
                "send_index": send_index,
                "send_name": send.name,
                "value": value,
                "actual_value": send.value,
                "display_value": self._param_str(send)
            }
        except Exception as e:
            self.log_message("Error setting send level: " + str(e))
            raise

    def _set_time_signature(self, numerator, denominator):
        """Set the song time signature"""
        try:
            self._song.signature_numerator = int(numerator)
            self._song.signature_denominator = int(denominator)
            return {
                "numerator": self._song.signature_numerator,
                "denominator": self._song.signature_denominator
            }
        except Exception as e:
            self.log_message("Error setting time signature: " + str(e))
            raise

    def _set_metronome(self, on):
        """Set metronome on/off"""
        try:
            self._song.metronome = bool(on)
            return {"metronome": self._song.metronome}
        except Exception as e:
            self.log_message("Error setting metronome: " + str(e))
            raise

    @staticmethod
    def _resolve_automatable(track, device_index, parameter_index, mixer_parameter=None):
        """Pick the parameter an envelope targets: a device parameter, or a mixer one.

        Live can automate volume, panning and sends inside a clip just like any device
        parameter, but they live on track.mixer_device rather than in track.devices,
        so they need their own lookup. `mixer_parameter` accepts "volume", "panning",
        or a send as "send_a"/"send_b"/... or "send_0"/"send_1"/...
        """
        if mixer_parameter:
            mixer = track.mixer_device
            key = str(mixer_parameter).strip().lower().replace(" ", "_")
            if key in ("volume", "vol"):
                return mixer.volume
            if key in ("panning", "pan"):
                return mixer.panning
            if key.startswith("send"):
                token = key[4:].lstrip("_")
                if token.isdigit():
                    idx = int(token)
                elif len(token) == 1 and token.isalpha():
                    idx = ord(token) - ord("a")
                else:
                    raise ValueError("Cannot parse send from %r" % (mixer_parameter,))
                sends = mixer.sends
                if idx < 0 or idx >= len(sends):
                    raise IndexError("Send index out of range (track has %d sends)" % len(sends))
                return sends[idx]
            raise ValueError("Unknown mixer parameter %r" % (mixer_parameter,))
        device = track.devices[device_index]
        return device.parameters[parameter_index]

    def _remove_notes_from_clip(self, track_index, clip_index, pitch=None,
                                start_time=None, end_time=None):
        """Remove notes from a MIDI clip, optionally narrowed to a pitch and a time span.

        Without a filter this clears the clip. There was previously no way to take a
        note back out, so fixing a single wrong note meant rebuilding the whole clip.
        """
        try:
            track = self._get_track(track_index)
            clip_slot = track.clip_slots[clip_index]
            if not clip_slot.has_clip:
                raise Exception("No clip in slot")
            clip = clip_slot.clip

            from_pitch = 0 if pitch is None else int(pitch)
            pitch_span = 128 if pitch is None else 1
            from_time = 0.0 if start_time is None else float(start_time)
            if end_time is None:
                time_span = float(clip.length) if start_time is None else 0.001
            else:
                time_span = max(0.0, float(end_time) - from_time)

            before = len(clip.get_notes(0, 0, clip.length, 128))
            try:
                clip.remove_notes_extended(from_pitch, pitch_span, from_time, time_span)
            except AttributeError:
                clip.remove_notes(from_time, from_pitch, time_span, pitch_span)
            after = len(clip.get_notes(0, 0, clip.length, 128))

            return {
                "track_index": track_index,
                "clip_index": clip_index,
                "notes_before": before,
                "notes_after": after,
                "removed": before - after
            }
        except Exception as e:
            self.log_message("Error removing notes: " + str(e))
            raise

    def _set_clip_envelope(self, track_index, clip_index, device_index, parameter_index, points,
                           mixer_parameter=None):
        """Set automation envelope points for a parameter in a clip.
        points: list of {"time": float, "value": float} (value is normalized 0-1)"""
        try:
            track = self._song.tracks[track_index]
            clip_slot = track.clip_slots[clip_index]
            if not clip_slot.has_clip:
                raise Exception("No clip in slot")
            clip = clip_slot.clip

            param = self._resolve_automatable(track, device_index, parameter_index, mixer_parameter)

            # Try to get existing envelope, or create one
            envelope = clip.automation_envelope(param)
            if envelope is None:
                # Create a new envelope for this parameter
                envelope = clip.create_automation_envelope(param)
            if envelope is None:
                raise Exception("Could not create automation envelope for parameter")

            # Sort points by time and interpolate smooth ramps between them
            sorted_points = sorted(points, key=lambda p: float(p.get("time", 0)))
            step_size = 0.25  # beats per interpolation step
            # A step inserted exactly at t0 does not cover t0 itself, so the very start
            # of the clip kept the parameter's old value. Lay one step down before it.
            if sorted_points:
                first = sorted_points[0]
                t_first = float(first.get("time", 0))
                v_first = float(first.get("value", 0))
                envelope.insert_step(t_first - step_size, step_size,
                                     param.min + v_first * (param.max - param.min))
            for i in range(len(sorted_points) - 1):
                t0 = float(sorted_points[i].get("time", 0))
                v0 = float(sorted_points[i].get("value", 0))
                t1 = float(sorted_points[i + 1].get("time", 0))
                v1 = float(sorted_points[i + 1].get("value", 0))
                segment_duration = t1 - t0
                num_steps = max(1, int(segment_duration / step_size))
                for s in range(num_steps):
                    frac = s / float(num_steps)
                    t = t0 + frac * segment_duration
                    v = v0 + frac * (v1 - v0)
                    actual = param.min + v * (param.max - param.min)
                    envelope.insert_step(t, step_size, actual)
            # Last point holds for 1 beat
            if sorted_points:
                last = sorted_points[-1]
                t = float(last.get("time", 0))
                v = float(last.get("value", 0))
                actual = param.min + v * (param.max - param.min)
                envelope.insert_step(t, 1.0, actual)

            return {
                "track_index": track_index,
                "clip_index": clip_index,
                "device_index": device_index,
                "parameter_index": parameter_index,
                "parameter_name": param.name,
                "points_set": len(points)
            }
        except Exception as e:
            self.log_message("Error setting clip envelope: " + str(e))
            raise

    def _get_clip_envelope(self, track_index, clip_index, device_index, parameter_index,
                                  mixer_parameter=None):
        """Read automation envelope data for a parameter in a clip."""
        try:
            track = self._song.tracks[track_index]
            clip_slot = track.clip_slots[clip_index]
            if not clip_slot.has_clip:
                raise Exception("No clip in slot")
            clip = clip_slot.clip

            param = self._resolve_automatable(track, device_index, parameter_index, mixer_parameter)

            envelope = clip.automation_envelope(param)
            if envelope is None:
                return {
                    "track_index": track_index,
                    "clip_index": clip_index,
                    "parameter_name": param.name,
                    "has_envelope": False,
                    "points": []
                }

            # Read envelope value at regular intervals across the clip
            clip_length = clip.length
            num_samples = min(int(clip_length), 64)  # Sample up to 64 points
            step = clip_length / num_samples if num_samples > 0 else 1.0
            points = []
            for i in range(num_samples):
                t = i * step
                val = envelope.value_at_time(t)
                # Normalize to 0-1
                param_range = param.max - param.min
                normalized = (val - param.min) / param_range if param_range > 0 else 0
                points.append({"time": round(t, 3), "value": round(normalized, 4)})

            return {
                "track_index": track_index,
                "clip_index": clip_index,
                "parameter_name": param.name,
                "has_envelope": True,
                "points": points
            }
        except Exception as e:
            self.log_message("Error getting clip envelope: " + str(e))
            raise

    def _clear_clip_envelope(self, track_index, clip_index, device_index, parameter_index,
                                    mixer_parameter=None):
        """Clear automation envelope for a parameter in a clip"""
        try:
            track = self._song.tracks[track_index]
            clip_slot = track.clip_slots[clip_index]
            if not clip_slot.has_clip:
                raise Exception("No clip in slot")
            clip = clip_slot.clip

            param = self._resolve_automatable(track, device_index, parameter_index, mixer_parameter)

            clip.clear_envelope(param)

            return {
                "track_index": track_index,
                "clip_index": clip_index,
                "parameter_name": param.name,
                "cleared": True
            }
        except Exception as e:
            self.log_message("Error clearing clip envelope: " + str(e))
            raise

    def _undo(self):
        """Undo the last action"""
        try:
            self._song.undo()
            return {"undone": True}
        except Exception as e:
            self.log_message("Error undoing: " + str(e))
            raise

    def _redo(self):
        """Redo the last undone action"""
        try:
            self._song.redo()
            return {"redone": True}
        except Exception as e:
            self.log_message("Error redoing: " + str(e))
            raise

    def _get_device_parameters(self, track_index, device_index):
        """Get all parameters of a device on a track"""
        try:
            track = self._get_track(track_index)
            if device_index < 0 or device_index >= len(track.devices):
                raise IndexError("Device index out of range")
            device = track.devices[device_index]
            parameters = []
            for i, p in enumerate(device.parameters):
                norm_val = 0
                if (p.max - p.min) != 0:
                    norm_val = (p.value - p.min) / (p.max - p.min)
                parameters.append({
                    "index": i,
                    "name": p.name,
                    "value": p.value,
                    "display_value": self._param_str(p),
                    "normalized_value": norm_val,
                    "min": p.min,
                    "max": p.max,
                    "is_quantized": p.is_quantized,
                    "is_enabled": p.is_enabled
                })
            return {
                "track_index": track_index,
                "track_name": track.name,
                "device_index": device_index,
                "device_name": device.name,
                "parameters": parameters
            }
        except Exception as e:
            self.log_message("Error getting device parameters: " + str(e))
            raise

    def _set_device_parameter(self, track_index, device_index, parameter_index, value):
        """Set a single device parameter using a normalized value (0.0 to 1.0)"""
        try:
            track = self._get_track(track_index)
            if device_index < 0 or device_index >= len(track.devices):
                raise IndexError("Device index out of range")
            device = track.devices[device_index]
            if parameter_index < 0 or parameter_index >= len(device.parameters):
                raise IndexError("Parameter index out of range")
            parameter = device.parameters[parameter_index]
            if value < 0.0 or value > 1.0:
                raise ValueError("Normalized value must be between 0.0 and 1.0")
            actual_value = parameter.min + value * (parameter.max - parameter.min)
            parameter.value = actual_value
            return {
                "parameter_name": parameter.name,
                "value": parameter.value,
                "display_value": self._param_str(parameter),
                "normalized_value": value
            }
        except Exception as e:
            self.log_message("Error setting device parameter: " + str(e))
            raise

    def _batch_set_device_parameters(self, track_index, device_index, parameter_indices, values):
        """Set multiple device parameters at once using normalized values (0.0 to 1.0)"""
        try:
            track = self._get_track(track_index)
            if device_index < 0 or device_index >= len(track.devices):
                raise IndexError("Device index out of range")
            device = track.devices[device_index]
            if len(parameter_indices) != len(values):
                raise ValueError("parameter_indices and values must have the same length")
            updated = []
            for i in range(len(parameter_indices)):
                p_idx = parameter_indices[i]
                val = values[i]
                if p_idx < 0 or p_idx >= len(device.parameters):
                    continue
                if val < 0.0 or val > 1.0:
                    continue
                param = device.parameters[p_idx]
                actual_val = param.min + val * (param.max - param.min)
                param.value = actual_val
                updated.append({
                    "index": p_idx,
                    "name": param.name,
                    "value": param.value,
                    "display_value": self._param_str(param),
                    "normalized_value": val
                })
            return {
                "updated_count": len(updated),
                "parameters": updated
            }
        except Exception as e:
            self.log_message("Error batch setting device parameters: " + str(e))
            raise

    def _create_midi_track(self, index):
        """Create a new MIDI track at the specified index"""
        try:
            # Create the track
            self._song.create_midi_track(index)
            
            # Get the new track
            new_track_index = len(self._song.tracks) - 1 if index == -1 else index
            new_track = self._song.tracks[new_track_index]
            
            result = {
                "index": new_track_index,
                "name": new_track.name
            }
            return result
        except Exception as e:
            self.log_message("Error creating MIDI track: " + str(e))
            raise
    
    
    def _set_track_name(self, track_index, name):
        """Set the name of a track"""
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            
            # Set the name
            track = self._song.tracks[track_index]
            track.name = name
            
            result = {
                "name": track.name
            }
            return result
        except Exception as e:
            self.log_message("Error setting track name: " + str(e))
            raise
    
    def _create_clip(self, track_index, clip_index, length):
        """Create a new MIDI clip in the specified track and clip slot"""
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            
            track = self._song.tracks[track_index]
            
            if clip_index < 0 or clip_index >= len(track.clip_slots):
                raise IndexError("Clip index out of range")
            
            clip_slot = track.clip_slots[clip_index]
            
            # Check if the clip slot already has a clip
            if clip_slot.has_clip:
                raise Exception("Clip slot already has a clip")
            
            # Create the clip
            clip_slot.create_clip(length)
            
            result = {
                "name": clip_slot.clip.name,
                "length": clip_slot.clip.length
            }
            return result
        except Exception as e:
            self.log_message("Error creating clip: " + str(e))
            raise
    
    @staticmethod
    def _arrangement_clip_at(track, clip, start):
        """The arrangement clip Live just created, and its index in track.arrangement_clips.

        Before Live 12.2, Track.create_midi_clip / create_audio_clip return None,
        so fall back to the clip that starts at `start`.
        """
        clips = list(track.arrangement_clips)
        if clip is not None:
            index = AbletonMCP._index_in(clips, clip)
            if index is not None:
                return clip, index
        for i, candidate in enumerate(clips):
            if abs(float(candidate.start_time) - start) < 0.001:
                return candidate, i
        return clip, -1

    def _midi_clip_via_session(self, track, start, length, live_notes):
        """Live 12.0.x has no Track.create_midi_clip: build the clip in an empty
        session slot, copy it with duplicate_clip_to_arrangement, then remove it.
        Borrows a new scene when the track has no empty slot."""
        borrowed_scene = None
        slot = next((s for s in track.clip_slots if not s.has_clip), None)
        if slot is None:
            borrowed_scene = len(self._song.scenes)
            self._song.create_scene(-1)
            slot = track.clip_slots[borrowed_scene]
        try:
            slot.create_clip(length)
            try:
                if live_notes:
                    slot.clip.set_notes(tuple(live_notes))
                return track.duplicate_clip_to_arrangement(slot.clip, start)
            finally:
                slot.delete_clip()
        finally:
            if borrowed_scene is not None:
                self._song.delete_scene(borrowed_scene)

    def _create_arrangement_midi_clip(self, track_index, time, length, notes=None):
        """Create a MIDI clip in the arrangement view at a given position with optional notes.

        Live 12.1.10+ has Track.create_midi_clip(start_time, length). Live 12.0.x
        goes through a temporary session clip and Track.duplicate_clip_to_arrangement.
        notes: optional list of note dicts to seed the clip with.
        """
        try:
            live_notes = validate_notes(notes) if notes else []
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")

            track = self._song.tracks[track_index]

            if not track.has_midi_input:
                raise Exception("Track {0} is not a MIDI track".format(track_index))

            start = float(time)
            length_val = float(length)
            if hasattr(track, 'create_midi_clip'):
                method = "create_midi_clip"
                # (start_time, length) in beats, not (start_time, end_time).
                clip, arrangement_index = self._arrangement_clip_at(
                    track, track.create_midi_clip(start, length_val), start)
                if live_notes and clip is not None:
                    clip.set_notes(tuple(live_notes))
            elif hasattr(track, 'duplicate_clip_to_arrangement'):
                method = "duplicate_clip_to_arrangement"
                clip, arrangement_index = self._arrangement_clip_at(
                    track, self._midi_clip_via_session(track, start, length_val, live_notes), start)
            else:
                raise Exception("This Live version can't create arrangement MIDI clips: it needs "
                                "Track.create_midi_clip (Live 12.1.10+) or "
                                "Track.duplicate_clip_to_arrangement (Live 12.0)")

            return {
                "track_index": track_index,
                "start_time": start,
                "length": length_val,
                "note_count": len(live_notes) if clip is not None else 0,
                "arrangement_clip_index": arrangement_index,
                "name": clip.name if clip else "",
                "method": method,
            }
        except Exception as e:
            self.log_message("Error creating arrangement MIDI clip: " + str(e))
            raise

    def _create_arrangement_audio_clip(self, track_index, file_path, time, length=None):
        """Create an audio clip from a file path in the arrangement view at a given position.

        Uses Track.create_audio_clip(file_path, position), which Live 12 exposes
        (present in 12.0.15; absent from Live 11).
        length is optional - if provided, the clip is trimmed/looped to that length.
        """
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")

            track = self._song.tracks[track_index]

            if not track.has_audio_input:
                raise Exception("Track {0} is not an audio track".format(track_index))

            if not hasattr(track, 'create_audio_clip'):
                raise Exception("This Live version has no Track.create_audio_clip; "
                                "arrangement audio clips need Live 12")

            start = float(time)
            clip, arrangement_index = self._arrangement_clip_at(
                track, track.create_audio_clip(file_path, start), start)

            if length is not None and clip is not None:
                try:
                    clip.end_time = start + float(length)
                except Exception:
                    pass  # length adjustment is best-effort

            result = {
                "track_index": track_index,
                "file_path": file_path,
                "start_time": start,
                "length": clip.length if clip else 0,
                "name": clip.name if clip else "",
                "arrangement_clip_index": arrangement_index,
            }
            return result
        except Exception as e:
            self.log_message("Error creating arrangement audio clip: " + str(e))
            raise

    def _create_audio_clip(self, track_index, clip_index, file_path):
        """Create an audio clip from a file path in a clip slot on an audio track."""
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")

            track = self._song.tracks[track_index]

            if not track.has_audio_input:
                raise Exception("Track {0} is not an audio track".format(track_index))

            if clip_index < 0 or clip_index >= len(track.clip_slots):
                raise IndexError("Clip index out of range")

            clip_slot = track.clip_slots[clip_index]

            if clip_slot.has_clip:
                raise Exception("Clip slot already has a clip")

            # Create audio clip from file path
            clip_slot.create_clip(file_path)

            clip = clip_slot.clip
            result = {
                "name": clip.name if clip else "unknown",
                "length": clip.length if clip else 0,
                "file_path": file_path,
                "track_index": track_index,
                "clip_index": clip_index
            }
            return result
        except Exception as e:
            self.log_message("Error creating audio clip: " + str(e))
            raise

    def _add_notes_to_clip(self, track_index, clip_index, notes):
        """Add MIDI notes to a clip"""
        try:
            live_notes = validate_notes(notes)
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            
            track = self._song.tracks[track_index]
            
            if clip_index < 0 or clip_index >= len(track.clip_slots):
                raise IndexError("Clip index out of range")
            
            clip_slot = track.clip_slots[clip_index]
            
            if not clip_slot.has_clip:
                raise Exception("No clip in slot")
            
            clip = clip_slot.clip

            # Add the notes
            clip.set_notes(tuple(live_notes))
            
            result = {
                "note_count": len(notes)
            }
            return result
        except Exception as e:
            self.log_message("Error adding notes to clip: " + str(e))
            raise
    
    def _set_clip_name(self, track_index, clip_index, name):
        """Set the name of a clip"""
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            
            track = self._song.tracks[track_index]
            
            if clip_index < 0 or clip_index >= len(track.clip_slots):
                raise IndexError("Clip index out of range")
            
            clip_slot = track.clip_slots[clip_index]
            
            if not clip_slot.has_clip:
                raise Exception("No clip in slot")
            
            clip = clip_slot.clip
            clip.name = name
            
            result = {
                "name": clip.name
            }
            return result
        except Exception as e:
            self.log_message("Error setting clip name: " + str(e))
            raise
    
    def _set_tempo(self, tempo):
        """Set the tempo of the session"""
        try:
            self._song.tempo = tempo
            
            result = {
                "tempo": self._song.tempo
            }
            return result
        except Exception as e:
            self.log_message("Error setting tempo: " + str(e))
            raise
    
    def _fire_clip(self, track_index, clip_index):
        """Fire a clip"""
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            
            track = self._song.tracks[track_index]
            
            if clip_index < 0 or clip_index >= len(track.clip_slots):
                raise IndexError("Clip index out of range")
            
            clip_slot = track.clip_slots[clip_index]
            
            # An empty slot on an armed track is a record button: firing it starts a
            # session recording, which never touches the arrangement.
            if not clip_slot.has_clip and not (track.can_be_armed and track.arm):
                raise Exception("No clip in slot")
            
            clip_slot.fire()
            
            result = {
                "fired": True,
                "recording": not clip_slot.has_clip
            }
            return result
        except Exception as e:
            self.log_message("Error firing clip: " + str(e))
            raise
    
    def _stop_clip(self, track_index, clip_index):
        """Stop a clip"""
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            
            track = self._song.tracks[track_index]
            
            if clip_index < 0 or clip_index >= len(track.clip_slots):
                raise IndexError("Clip index out of range")
            
            clip_slot = track.clip_slots[clip_index]
            
            clip_slot.stop()
            
            result = {
                "stopped": True
            }
            return result
        except Exception as e:
            self.log_message("Error stopping clip: " + str(e))
            raise
    
    
    def _play_arrangement(self, time=None):
        """Stop session clips, return to arrangement, optionally seek, and play."""
        try:
            self._song.stop_all_clips()
            self._song.back_to_arranger = False
            if time is not None:
                self._song.current_song_time = float(time)
            self._song.start_playing()
            return {
                "playing": True,
                "position": self._song.current_song_time
            }
        except Exception as e:
            self.log_message("Error playing arrangement: " + str(e))
            raise

    def _start_playback(self):
        """Start playing the session"""
        try:
            self._song.start_playing()

            result = {
                "playing": self._song.is_playing
            }
            return result
        except Exception as e:
            self.log_message("Error starting playback: " + str(e))
            raise
    
    def _stop_playback(self):
        """Stop playing the session"""
        try:
            self._song.stop_playing()
            
            result = {
                "playing": self._song.is_playing
            }
            return result
        except Exception as e:
            self.log_message("Error stopping playback: " + str(e))
            raise
    
    def _get_browser_item(self, uri, path):
        """Get a browser item by URI or path"""
        try:
            # Access the application's browser instance instead of creating a new one
            app = self.application()
            if not app:
                raise RuntimeError("Could not access Live application")
                
            result = {
                "uri": uri,
                "path": path,
                "found": False
            }
            
            # Try to find by URI first if provided
            if uri:
                item = self._find_browser_item_by_uri(app.browser, uri)
                if item:
                    result["found"] = True
                    result["item"] = {
                        "name": item.name,
                        "is_folder": item.is_folder,
                        "is_device": item.is_device,
                        "is_loadable": item.is_loadable,
                        "uri": item.uri
                    }
                    return result
            
            # If URI not provided or not found, try by path
            if path:
                # Parse the path and navigate to the specified item
                path_parts = path.split("/")
                
                # Determine the root based on the first part
                current_item = None
                if path_parts[0].lower() == "nstruments":
                    current_item = app.browser.instruments
                elif path_parts[0].lower() == "sounds":
                    current_item = app.browser.sounds
                elif path_parts[0].lower() == "drums":
                    current_item = app.browser.drums
                elif path_parts[0].lower() == "audio_effects":
                    current_item = app.browser.audio_effects
                elif path_parts[0].lower() == "midi_effects":
                    current_item = app.browser.midi_effects
                else:
                    # Default to instruments if not specified
                    current_item = app.browser.instruments
                    # Don't skip the first part in this case
                    path_parts = ["instruments"] + path_parts
                
                # Navigate through the path
                for i in range(1, len(path_parts)):
                    part = path_parts[i]
                    if not part:  # Skip empty parts
                        continue
                    
                    found = False
                    for child in current_item.children:
                        if child.name.lower() == part.lower():
                            current_item = child
                            found = True
                            break
                    
                    if not found:
                        result["error"] = "Path part '{0}' not found".format(part)
                        return result
                
                # Found the item
                result["found"] = True
                result["item"] = {
                    "name": current_item.name,
                    "is_folder": current_item.is_folder,
                    "is_device": current_item.is_device,
                    "is_loadable": current_item.is_loadable,
                    "uri": current_item.uri
                }
            
            return result
        except Exception as e:
            self.log_message("Error getting browser item: " + str(e))
            self.log_message(traceback.format_exc())
            raise   
    
    
    
    def _load_browser_item(self, track_index, item_uri, clip_index=None):
        """Load a browser item onto a track by its URI. Use -1 for master track.
        If clip_index is provided, selects that clip slot before loading (needed for .alc clips)."""
        try:
            track = self._get_track(track_index)

            # Access the application's browser instance instead of creating a new one
            app = self.application()

            # Find the browser item by URI
            item = self._find_browser_item_by_uri(app.browser, item_uri)

            if not item:
                raise ValueError("Browser item with URI '{0}' not found".format(item_uri))

            # Select the track
            self._song.view.selected_track = track

            # If clip_index provided, select that clip slot so .alc clips land there
            if clip_index is not None and hasattr(track, 'clip_slots'):
                if clip_index < len(track.clip_slots):
                    self._song.view.highlighted_clip_slot = track.clip_slots[clip_index]

            # Load the item
            app.browser.load_item(item)
            
            result = {
                "loaded": True,
                "item_name": item.name,
                "track_name": track.name,
                "uri": item_uri
            }
            return result
        except Exception as e:
            self.log_message("Error loading browser item: {0}".format(str(e)))
            self.log_message(traceback.format_exc())
            raise
    
    def _find_browser_item_by_uri(self, browser_or_item, uri, max_depth=10, current_depth=0):
        """Find a browser item by its URI"""
        try:
            # Check if this is the item we're looking for
            if hasattr(browser_or_item, 'uri') and browser_or_item.uri == uri:
                return browser_or_item
            
            # Stop recursion if we've reached max depth
            if current_depth >= max_depth:
                return None
            
            # Check if this is a browser with root categories
            if hasattr(browser_or_item, 'instruments'):
                # Check all main categories
                categories = [
                    browser_or_item.instruments,
                    browser_or_item.sounds,
                    browser_or_item.drums,
                    browser_or_item.audio_effects,
                    browser_or_item.midi_effects,
                ]
                # Add optional categories that may not exist on all versions
                # 'plugins' holds third-party VST2/VST3/AU devices, e.g.
                # query:Plugins#VST3:Valhalla%20DSP:ValhallaRoom
                # (Plugins > VST3 > vendor > plugin = depth 4, well under max_depth).
                for attr in ['plugins', 'clips', 'samples', 'packs', 'user_library', 'current_project', 'max_for_live']:
                    if hasattr(browser_or_item, attr):
                        cat = getattr(browser_or_item, attr)
                        if cat is not None:
                            categories.append(cat)

                # A plugin URI only lives under Plugins: search it first rather
                # than walking the (much larger) sample and pack trees before it.
                if isinstance(uri, str) and uri.startswith('query:Plugins'):
                    plugins_cat = getattr(browser_or_item, 'plugins', None)
                    if plugins_cat is not None:
                        categories = [plugins_cat] + [c for c in categories if c is not plugins_cat]

                for category in categories:
                    item = self._find_browser_item_by_uri(category, uri, max_depth, current_depth + 1)
                    if item:
                        return item
                
                return None
            
            # Check if this item has children
            if hasattr(browser_or_item, 'children') and browser_or_item.children:
                for child in browser_or_item.children:
                    item = self._find_browser_item_by_uri(child, uri, max_depth, current_depth + 1)
                    if item:
                        return item
            
            return None
        except Exception as e:
            self.log_message("Error finding browser item by URI: {0}".format(str(e)))
            return None
    
    # Helper methods
    
    def _get_device_type(self, device):
        """Get the type of a device"""
        try:
            # Simple heuristic - in a real implementation you'd look at the device class
            if device.can_have_drum_pads:
                return "drum_machine"
            elif device.can_have_chains:
                return "rack"
            elif "instrument" in device.class_display_name.lower():
                return "instrument"
            elif "audio_effect" in device.class_name.lower():
                return "audio_effect"
            elif "midi_effect" in device.class_name.lower():
                return "midi_effect"
            else:
                return "unknown"
        except:
            return "unknown"
    
    def get_browser_tree(self, category_type="all"):
        """
        Get a simplified tree of browser categories.
        
        Args:
            category_type: Type of categories to get ('all', 'instruments', 'sounds', etc.)
            
        Returns:
            Dictionary with the browser tree structure
        """
        try:
            # Access the application's browser instance instead of creating a new one
            app = self.application()
            if not app:
                raise RuntimeError("Could not access Live application")
                
            # Check if browser is available
            if not hasattr(app, 'browser') or app.browser is None:
                raise RuntimeError("Browser is not available in the Live application")
            
            # Log available browser attributes to help diagnose issues
            browser_attrs = [attr for attr in dir(app.browser) if not attr.startswith('_')]
            self.log_message("Available browser attributes: {0}".format(browser_attrs))
            
            result = {
                "type": category_type,
                "categories": [],
                "available_categories": browser_attrs
            }
            
            # Helper function to process a browser item and its children
            def process_item(item, depth=0):
                if not item:
                    return None
                
                result = {
                    "name": item.name if hasattr(item, 'name') else "Unknown",
                    "is_folder": hasattr(item, 'children') and bool(item.children),
                    "is_device": hasattr(item, 'is_device') and item.is_device,
                    "is_loadable": hasattr(item, 'is_loadable') and item.is_loadable,
                    "uri": item.uri if hasattr(item, 'uri') else None,
                    "children": []
                }
                
                
                return result
            
            # Process based on category type and available attributes
            if (category_type == "all" or category_type == "instruments") and hasattr(app.browser, 'instruments'):
                try:
                    instruments = process_item(app.browser.instruments)
                    if instruments:
                        instruments["name"] = "Instruments"  # Ensure consistent naming
                        result["categories"].append(instruments)
                except Exception as e:
                    self.log_message("Error processing instruments: {0}".format(str(e)))
            
            if (category_type == "all" or category_type == "sounds") and hasattr(app.browser, 'sounds'):
                try:
                    sounds = process_item(app.browser.sounds)
                    if sounds:
                        sounds["name"] = "Sounds"  # Ensure consistent naming
                        result["categories"].append(sounds)
                except Exception as e:
                    self.log_message("Error processing sounds: {0}".format(str(e)))
            
            if (category_type == "all" or category_type == "drums") and hasattr(app.browser, 'drums'):
                try:
                    drums = process_item(app.browser.drums)
                    if drums:
                        drums["name"] = "Drums"  # Ensure consistent naming
                        result["categories"].append(drums)
                except Exception as e:
                    self.log_message("Error processing drums: {0}".format(str(e)))
            
            if (category_type == "all" or category_type == "audio_effects") and hasattr(app.browser, 'audio_effects'):
                try:
                    audio_effects = process_item(app.browser.audio_effects)
                    if audio_effects:
                        audio_effects["name"] = "Audio Effects"  # Ensure consistent naming
                        result["categories"].append(audio_effects)
                except Exception as e:
                    self.log_message("Error processing audio_effects: {0}".format(str(e)))
            
            if (category_type == "all" or category_type == "midi_effects") and hasattr(app.browser, 'midi_effects'):
                try:
                    midi_effects = process_item(app.browser.midi_effects)
                    if midi_effects:
                        midi_effects["name"] = "MIDI Effects"
                        result["categories"].append(midi_effects)
                except Exception as e:
                    self.log_message("Error processing midi_effects: {0}".format(str(e)))
            
            # Try to process other potentially available categories
            for attr in browser_attrs:
                if attr not in ['instruments', 'sounds', 'drums', 'audio_effects', 'midi_effects'] and \
                   (category_type == "all" or category_type == attr):
                    try:
                        item = getattr(app.browser, attr)
                        if hasattr(item, 'children') or hasattr(item, 'name'):
                            category = process_item(item)
                            if category:
                                category["name"] = attr.capitalize()
                                result["categories"].append(category)
                    except Exception as e:
                        self.log_message("Error processing {0}: {1}".format(attr, str(e)))
            
            self.log_message("Browser tree generated for {0} with {1} root categories".format(
                category_type, len(result['categories'])))
            return result
            
        except Exception as e:
            self.log_message("Error getting browser tree: {0}".format(str(e)))
            self.log_message(traceback.format_exc())
            raise
    
    def get_browser_items_at_path(self, path):
        """
        Get browser items at a specific path.
        
        Args:
            path: Path in the format "category/folder/subfolder"
                 where category is one of: instruments, sounds, drums, audio_effects, midi_effects
                 or any other available browser category
                 
        Returns:
            Dictionary with items at the specified path
        """
        try:
            # Access the application's browser instance instead of creating a new one
            app = self.application()
            if not app:
                raise RuntimeError("Could not access Live application")
                
            # Check if browser is available
            if not hasattr(app, 'browser') or app.browser is None:
                raise RuntimeError("Browser is not available in the Live application")
            
            # Log available browser attributes to help diagnose issues
            browser_attrs = [attr for attr in dir(app.browser) if not attr.startswith('_')]
            self.log_message("Available browser attributes: {0}".format(browser_attrs))
                
            # Parse the path
            path_parts = path.split("/")
            if not path_parts:
                raise ValueError("Invalid path")
            
            # Determine the root category
            root_category = path_parts[0].lower()
            current_item = None
            
            # Check standard categories first
            if root_category == "instruments" and hasattr(app.browser, 'instruments'):
                current_item = app.browser.instruments
            elif root_category == "sounds" and hasattr(app.browser, 'sounds'):
                current_item = app.browser.sounds
            elif root_category == "drums" and hasattr(app.browser, 'drums'):
                current_item = app.browser.drums
            elif root_category == "audio_effects" and hasattr(app.browser, 'audio_effects'):
                current_item = app.browser.audio_effects
            elif root_category == "midi_effects" and hasattr(app.browser, 'midi_effects'):
                current_item = app.browser.midi_effects
            else:
                # Try to find the category in other browser attributes
                found = False
                for attr in browser_attrs:
                    if attr.lower() == root_category:
                        try:
                            current_item = getattr(app.browser, attr)
                            found = True
                            break
                        except Exception as e:
                            self.log_message("Error accessing browser attribute {0}: {1}".format(attr, str(e)))
                
                if not found:
                    # If we still haven't found the category, return available categories
                    return {
                        "path": path,
                        "error": "Unknown or unavailable category: {0}".format(root_category),
                        "available_categories": browser_attrs,
                        "items": []
                    }
            
            # Navigate through the path
            for i in range(1, len(path_parts)):
                part = path_parts[i]
                if not part:  # Skip empty parts
                    continue
                
                if not hasattr(current_item, 'children'):
                    return {
                        "path": path,
                        "error": "Item at '{0}' has no children".format('/'.join(path_parts[:i])),
                        "items": []
                    }
                
                found = False
                for child in current_item.children:
                    if hasattr(child, 'name') and child.name.lower() == part.lower():
                        current_item = child
                        found = True
                        break
                
                if not found:
                    return {
                        "path": path,
                        "error": "Path part '{0}' not found".format(part),
                        "items": []
                    }
            
            # Get items at the current path
            items = []
            if hasattr(current_item, 'children'):
                for child in current_item.children:
                    item_info = {
                        "name": child.name if hasattr(child, 'name') else "Unknown",
                        "is_folder": hasattr(child, 'children') and bool(child.children),
                        "is_device": hasattr(child, 'is_device') and child.is_device,
                        "is_loadable": hasattr(child, 'is_loadable') and child.is_loadable,
                        "uri": child.uri if hasattr(child, 'uri') else None
                    }
                    items.append(item_info)
            
            result = {
                "path": path,
                "name": current_item.name if hasattr(current_item, 'name') else "Unknown",
                "uri": current_item.uri if hasattr(current_item, 'uri') else None,
                "is_folder": hasattr(current_item, 'children') and bool(current_item.children),
                "is_device": hasattr(current_item, 'is_device') and current_item.is_device,
                "is_loadable": hasattr(current_item, 'is_loadable') and current_item.is_loadable,
                "items": items
            }
            
            self.log_message("Retrieved {0} items at path: {1}".format(len(items), path))
            return result
            
        except Exception as e:
            self.log_message("Error getting browser items at path: {0}".format(str(e)))
            self.log_message(traceback.format_exc())
            raise
