import sys
import time
import json
import threading
import subprocess
import platform
import re
from datetime import datetime, timedelta
from pathlib import Path
import requests
from PIL import Image, ImageDraw, ImageFont
import pystray
from pystray import MenuItem as item

class GameTimeTracker:
    def __init__(self):
        self.cache_file = Path.home() / ".game_time_tracker_cache.json"
        self.current_game = "DayZ"
        self.current_server = None
        self.official_only = False
        self.servers = {"DayZ": [], "SCUM": []}
        self.server_data = {}
        self.running = True
        self.update_interval = 60
        self.ping_cache = {}
        
        self.game_ids = {
            "DayZ": "dayz",
            "SCUM": "scum"
        }
        
        self.load_cache()
        self.icon = None
        
    def load_cache(self):
        if self.cache_file.exists():
            try:
                with open(self.cache_file, 'r') as f:
                    cache = json.load(f)
                    self.servers = cache.get("servers", {"DayZ": [], "SCUM": []})
                    self.current_game = cache.get("current_game", "DayZ")
                    self.current_server = cache.get("current_server")
                    self.ping_cache = cache.get("ping_cache", {})
                    self.official_only = cache.get("official_only", False)
            except Exception as e:
                print(f"Error loading cache: {e}")
    
    def save_cache(self):
        try:
            cache = {
                "servers": self.servers,
                "current_game": self.current_game,
                "current_server": self.current_server,
                "ping_cache": self.ping_cache,
                "official_only": self.official_only
            }
            with open(self.cache_file, 'w') as f:
                json.dump(cache, f)
        except Exception as e:
            print(f"Error saving cache: {e}")
    
    def ping_server(self, ip):
        if not ip:
            return None
        
        cache_key = ip
        if cache_key in self.ping_cache:
            cached_time, cached_ping = self.ping_cache[cache_key]
            if time.time() - cached_time < 300:
                return cached_ping
        
        try:
            param = '-n' if platform.system().lower() == 'windows' else '-c'
            command = ['ping', param, '1', '-w', '1000', ip]
            
            result = subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=2,
                creationflags=subprocess.CREATE_NO_WINDOW if platform.system().lower() == 'windows' else 0
            )
            
            output = result.stdout.decode('utf-8', errors='ignore')
            
            if 'time=' in output.lower() or 'time<' in output.lower():
                for line in output.split('\n'):
                    if 'time' in line.lower():
                        match = re.search(r'time[<=](\d+\.?\d*)', line.lower())
                        if match:
                            ping_ms = float(match.group(1))
                            self.ping_cache[cache_key] = (time.time(), ping_ms)
                            return ping_ms
            
            return None
            
        except Exception as e:
            print(f"Error pinging {ip}: {e}")
            return None
    
    def is_australian_server(self, server_name, server_country):
        name_lower = server_name.lower()
        
        if server_country and server_country.upper() == "AU":
            return True
        
        au_indicators = [
            " au ", " au|", "|au|", "[au]", "(au)", "-au-", 
            "australia", "australian", "aussie", "sydney", 
            "melbourne", "brisbane", "perth", "adelaide",
            "oceania", " oce ", "[oce]", "(oce)"
        ]
        
        for indicator in au_indicators:
            if indicator in name_lower:
                return True
        
        if name_lower.startswith("au ") or name_lower.startswith("au-") or name_lower.startswith("au|"):
            return True
        if name_lower.endswith(" au") or name_lower.endswith("-au") or name_lower.endswith("|au"):
            return True
        
        return False
    
    def is_official_server(self, server_name, game):
        name = server_name.strip()
        name_lower = name.lower()
        
        if game == "DayZ":
            # Official format: "1234 | ASIA PACIFIC - SY"
            pattern = r'^\d+\s*\|\s*[A-Z\s]+\s*-\s*[A-Z]{2}'
            
            if re.match(pattern, name.upper()):
                if 'asia pacific' in name_lower or 'oceania' in name_lower:
                    return True
                au_city_codes = ['sy', 'me', 'br', 'pe', 'ad']
                parts = name.split('-')
                if len(parts) >= 2:
                    city_code = parts[-1].strip().lower()
                    if city_code in au_city_codes:
                        return True
            
            return False
        
        elif game == "SCUM":
            if name.startswith("SCUM ") or name.startswith("Official"):
                community_indicators = [
                    'discord', 'pvp', 'pve', 'modded', 'boosted',
                    'loot', 'custom', 'squad', 'x2', 'x5', 'x10'
                ]
                for indicator in community_indicators:
                    if indicator in name_lower:
                        return False
                if name.count('|') <= 1 and name.count('*') == 0:
                    return True
            return False
        
        return False
    
    def fetch_servers(self, game):
        try:
            game_id = self.game_ids.get(game)
            if not game_id:
                return []
            
            print(f"Fetching Australian servers for {game}...")
            
            url = f"https://api.battlemetrics.com/servers"
            params = {
                "filter[game]": game_id,
                "filter[status]": "online",
                "filter[countries][]": "AU",
                "page[size]": 100,
                "sort": "-players"
            }
            
            response = requests.get(url, params=params, timeout=10)
            response.raise_for_status()
            
            data = response.json()
            servers = []
            
            print(f"Processing servers...")
            
            for server in data.get("data", []):
                attrs = server.get("attributes", {})
                server_name = attrs.get("name", "")
                country = attrs.get("country")
                ip = attrs.get("ip")
                
                if self.is_australian_server(server_name, country):
                    ping = self.ping_server(ip) if ip else None
                    
                    server_data = {
                        "id": server.get("id"),
                        "name": server_name,
                        "players": attrs.get("players", 0),
                        "maxPlayers": attrs.get("maxPlayers", 0),
                        "ip": ip,
                        "port": attrs.get("port"),
                        "details": attrs.get("details", {}),
                        "country": country,
                        "is_official": self.is_official_server(server_name, game)
                    }
                    
                    if ping is not None:
                        server_data["ping"] = round(ping, 1)
                        print(f"✓ {server_name[:50]} - {ping:.1f}ms")
                    else:
                        server_data["ping"] = 999
                        print(f"✓ {server_name[:50]} - ping unavailable")
                    
                    servers.append(server_data)
            
            servers.sort(key=lambda x: x["ping"])
            
            self.servers[game] = servers
            self.save_cache()
            
            # If current server is in the new list, update icon
            if self.current_server and self.icon:
                for server in servers:
                    if server["id"] == self.current_server:
                        self.update_icon_for_server()
                        break
            
            print(f"Found {len(servers)} Australian servers")
            return servers
            
        except Exception as e:
            print(f"Error fetching servers for {game}: {e}")
            return self.servers.get(game, [])
    
    def get_server_info(self, server_id):
        try:
            url = f"https://api.battlemetrics.com/servers/{server_id}"
            response = requests.get(url, timeout=10)
            response.raise_for_status()
            
            data = response.json()
            attrs = data.get("data", {}).get("attributes", {})
            
            return {
                "name": attrs.get("name"),
                "players": attrs.get("players", 0),
                "maxPlayers": attrs.get("maxPlayers", 0),
                "status": attrs.get("status"),
                "details": attrs.get("details", {}),
                "time": attrs.get("details", {}).get("time")
            }
        except Exception as e:
            print(f"Error getting server info: {e}")
            return None
    
    def calculate_dayz_time(self, server_details):
        time_str = server_details.get("time", "")
        if time_str:
            return time_str
        return "Unknown"
    
    def calculate_scum_time(self, server_details):
        time_str = server_details.get("time", "")
        if time_str:
            return time_str
        return "Unknown"
    
    def get_current_info(self):
        if not self.current_server:
            return "No server selected"
        
        info = self.get_server_info(self.current_server)
        if not info:
            return "Error fetching data"
        
        current_server_data = None
        for server in self.servers.get(self.current_game, []):
            if server["id"] == self.current_server:
                current_server_data = server
                break
        
        ping_str = ""
        if current_server_data and "ping" in current_server_data:
            ping_str = f"Ping: {current_server_data['ping']}ms\n"
        
        game_time = "Unknown"
        if self.current_game == "DayZ":
            game_time = self.calculate_dayz_time(info.get("details", {}))
        elif self.current_game == "SCUM":
            game_time = self.calculate_scum_time(info.get("details", {}))
        
        return (f"{self.current_game}\n"
                f"{info['name'][:30]}...\n"
                f"Time: {game_time}\n"
                f"{ping_str}"
                f"Players: {info['players']}/{info['maxPlayers']}")
    
    def create_icon(self, icon_type='clock'):
        """Create system tray icon
        icon_type: 'clock', 'sun', or 'moon'
        """
        img = Image.new('RGB', (64, 64), color='black')
        draw = ImageDraw.Draw(img)
        
        if icon_type == 'sun':
            # Draw sun - yellow circle with rays
            draw.ellipse([16, 16, 48, 48], fill='yellow', outline='orange', width=2)
            # Sun rays
            rays = [
                [(32, 4), (32, 12)],    # top
                [(32, 52), (32, 60)],   # bottom
                [(4, 32), (12, 32)],    # left
                [(52, 32), (60, 32)],   # right
                [(12, 12), (18, 18)],   # top-left
                [(46, 12), (52, 18)],   # top-right
                [(12, 52), (18, 46)],   # bottom-left
                [(46, 52), (52, 46)],   # bottom-right
            ]
            for ray in rays:
                draw.line(ray, fill='yellow', width=3)
                
        elif icon_type == 'moon':
            # Draw crescent moon - white
            draw.ellipse([16, 16, 48, 48], fill='white', outline='lightgray', width=2)
            # Create crescent by drawing a darker circle over part of it
            draw.ellipse([20, 16, 52, 48], fill='black', outline='black')
            
        else:  # clock
            # Draw a clock-like circle
            draw.ellipse([8, 8, 56, 56], fill='navy', outline='white', width=2)
            # Draw clock hands (simplified)
            draw.line([32, 32, 32, 16], fill='yellow', width=3)
            draw.line([32, 32, 44, 32], fill='yellow', width=2)
        
        return img
    
    def get_icon_type_for_time(self, time_str):
        """Determine which icon to show based on in-game time"""
        if not time_str or time_str == "?" or time_str == "Unknown":
            return 'clock'
        
        try:
            # Try to parse time string (format could be "14:30", "2:30 PM", etc.)
            # Most common format is "HH:MM"
            if ':' in time_str:
                hour_str = time_str.split(':')[0].strip()
                hour = int(hour_str)
                
                # 6am to 6pm = sun, otherwise moon
                if 6 <= hour < 18:
                    return 'sun'
                else:
                    return 'moon'
        except:
            pass
        
        return 'clock'
    
    def update_icon_for_server(self):
        """Update the tray icon based on current server time"""
        if not self.current_server or not self.icon:
            return
        
        # Get current server data
        current_server_data = None
        for server in self.servers.get(self.current_game, []):
            if server["id"] == self.current_server:
                current_server_data = server
                break
        
        if current_server_data:
            time_str = current_server_data.get("details", {}).get("time", "")
            icon_type = self.get_icon_type_for_time(time_str)
            new_icon = self.create_icon(icon_type)
            self.icon.icon = new_icon
    
    def update_loop(self):
        while self.running:
            if self.current_server:
                info = self.get_server_info(self.current_server)
                if info:
                    self.server_data[self.current_server] = info
                    
                    # Update the server details in the cached servers list
                    for server in self.servers.get(self.current_game, []):
                        if server["id"] == self.current_server:
                            server["details"] = info.get("details", {})
                            server["players"] = info.get("players", 0)
                            server["maxPlayers"] = info.get("maxPlayers", 0)
                            break
                    
                    if self.icon:
                        self.icon.title = self.get_current_info()
                        # Update icon based on time of day
                        self.update_icon_for_server()
            time.sleep(self.update_interval)
    
    def update_menu_display(self):
        if self.icon:
            self.icon.menu = self.create_menu()
            self.icon.update_menu()
    
    def on_quit(self, icon, item):
        self.running = False
        icon.stop()
    
    def on_refresh_servers(self, icon, item):
        def refresh():
            self.ping_cache.clear()
            self.fetch_servers(self.current_game)
            self.update_menu_display()
        
        thread = threading.Thread(target=refresh, daemon=True)
        thread.start()
    
    def on_select_game(self, game):
        def handler(icon, item):
            self.current_game = game
            self.current_server = None
            self.servers[game] = []
            self.save_cache()
            
            if self.icon:
                self.icon.title = f"{game} - Loading servers..."
                self.update_menu_display()
            
            def fetch():
                self.fetch_servers(game)
                if self.icon:
                    self.icon.title = "Game Time Tracker"
                    self.update_menu_display()
            
            thread = threading.Thread(target=fetch, daemon=True)
            thread.start()
        return handler
    
    def on_select_server(self, server):
        def handler(icon, item):
            self.current_server = server["id"]
            self.save_cache()
            if self.icon:
                info = self.get_current_info()
                self.icon.title = info
                # Update icon based on server time
                self.update_icon_for_server()
        return handler
    
    def on_toggle_official_only(self, icon, item):
        self.official_only = not self.official_only
        self.save_cache()
        self.update_menu_display()
    
    def create_menu(self):
        game_menu = [
            item("DayZ", self.on_select_game("DayZ"), 
                 checked=lambda item: self.current_game == "DayZ"),
            item("SCUM", self.on_select_game("SCUM"),
                 checked=lambda item: self.current_game == "SCUM")
        ]
        
        servers = self.servers.get(self.current_game, [])
        
        for server in servers:
            if "is_official" not in server:
                server["is_official"] = self.is_official_server(server["name"], self.current_game)
        
        if self.official_only:
            servers = [s for s in servers if s.get("is_official", False)]
        
        server_items = []
        for server in servers:
            name = server["name"][:30]
            players = f"{server['players']}/{server['maxPlayers']}"
            ping = server.get("ping", "?")
            
            # Get time of day from server details
            time_str = server.get("details", {}).get("time", "")
            if not time_str:
                time_str = "?"
            
            prefix = "[OFF] " if server.get("is_official", False) else ""
            label = f"{prefix}{name} | {time_str} | {ping}ms | {players}"
            
            server_items.append(
                item(label, self.on_select_server(server),
                     checked=lambda item, sid=server["id"]: self.current_server == sid)
            )
        
        if not server_items:
            if self.official_only:
                server_items = [item("No official AU servers (uncheck filter)", None, enabled=False)]
            else:
                server_items = [item("No Australian servers found (Click Refresh)", None, enabled=False)]
        
        return pystray.Menu(
            item("Game", pystray.Menu(*game_menu)),
            item("Official Servers Only", self.on_toggle_official_only,
                 checked=lambda item: self.official_only),
            item("Australian Servers", pystray.Menu(*server_items)),
            item("Refresh Servers", self.on_refresh_servers),
            pystray.Menu.SEPARATOR,
            item("Quit", self.on_quit)
        )
    
    def run(self):
        image = self.create_icon()
        self.icon = pystray.Icon(
            "game_time_tracker",
            image,
            "Game Time Tracker - Loading...",
            menu=self.create_menu()
        )
        
        def initial_fetch():
            self.fetch_servers(self.current_game)
            if self.icon:
                self.icon.title = "Game Time Tracker"
                self.update_menu_display()
                
                # If there's a current server from cache, load its info
                if self.current_server:
                    info = self.get_current_info()
                    self.icon.title = info
                    self.update_icon_for_server()
        
        fetch_thread = threading.Thread(target=initial_fetch, daemon=True)
        fetch_thread.start()
        
        update_thread = threading.Thread(target=self.update_loop, daemon=True)
        update_thread.start()
        
        self.icon.run()

if __name__ == "__main__":
    try:
        tracker = GameTimeTracker()
        tracker.run()
    except KeyboardInterrupt:
        print("Shutting down...")
        sys.exit(0)
    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
