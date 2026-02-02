from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
import time
import logging
import socket
import platform
import os
import pwd
import subprocess
import uuid
from datetime import datetime
import requests  # For Discord webhook
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

# ============= CONFIGURATION =============
HONEYPATH = "/home/pi/Desktop/CreditCards_2026.xlsx"
LOGFILE = "/var/log/honeyfile.log"

# Discord Configuration (Optional)
DISCORD_WEBHOOK_URL = "YOUR_DISCORD_WEBHOOK_URL_HERE"  # Get from Discord Server Settings > Integrations > Webhooks
ENABLE_DISCORD = False  # Set to True to enable Discord alerts

# Email Configuration (Optional)
ENABLE_EMAIL = False  # Set to True to enable email alerts
EMAIL_FROM = "your-email@gmail.com"
EMAIL_PASSWORD = "your-app-password"  # Use app-specific password for Gmail
EMAIL_TO = "security-team@example.com"
SMTP_SERVER = "smtp.gmail.com"
SMTP_PORT = 587
# =========================================

logging.basicConfig(filename=LOGFILE,
                    level=logging.INFO,
                    format="%(asctime)s - %(message)s")

class HoneyHandler(FileSystemEventHandler):
    
    def get_system_info(self):
        """Collect comprehensive system information about the access"""
        info = {}
        
        try:
            # Basic System Info
            info['hostname'] = socket.gethostname()
            info['os'] = platform.system()
            info['os_version'] = platform.version()
            info['os_release'] = platform.release()
            info['architecture'] = platform.machine()
            info['processor'] = platform.processor()
            
            # Network Info
            try:
                info['local_ip'] = socket.gethostbyname(socket.gethostname())
            except:
                info['local_ip'] = "Unable to determine"
            
            # MAC Address
            mac = uuid.getnode()
            info['mac_address'] = ':'.join(('%012X' % mac)[i:i+2] for i in range(0, 12, 2))
            
            # User Info
            try:
                info['username'] = pwd.getpwuid(os.getuid()).pw_name
            except:
                info['username'] = os.getenv('USER', 'Unknown')
            
            # Additional User Details
            try:
                info['uid'] = os.getuid()
                info['gid'] = os.getgid()
            except:
                info['uid'] = 'Unknown'
                info['gid'] = 'Unknown'
            
            # Uptime
            try:
                with open('/proc/uptime', 'r') as f:
                    uptime_seconds = float(f.readline().split()[0])
                    info['system_uptime'] = f"{uptime_seconds / 3600:.2f} hours"
            except:
                info['system_uptime'] = "Unable to determine"
            
            # Current Processes (top 5 by CPU)
            try:
                ps_output = subprocess.check_output(['ps', 'aux', '--sort=-%cpu'], 
                                                   universal_newlines=True).split('\n')[1:6]
                info['top_processes'] = [line.split()[10] if len(line.split()) > 10 else 'N/A' 
                                        for line in ps_output if line]
            except:
                info['top_processes'] = []
            
            # Network Connections (if accessible)
            try:
                netstat = subprocess.check_output(['ss', '-tunap'], 
                                                 universal_newlines=True, 
                                                 stderr=subprocess.DEVNULL)
                # Count active connections
                connections = len([line for line in netstat.split('\n') if 'ESTAB' in line])
                info['active_connections'] = connections
            except:
                info['active_connections'] = 'Unable to determine'
            
            # Timestamp
            info['timestamp'] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            
        except Exception as e:
            logging.error(f"Error collecting system info: {e}")
        
        return info
    
    def format_alert_message(self, event_type, info):
        """Format a detailed alert message"""
        message = f"""
🚨 HONEYFILE ALERT: {event_type.upper()} 🚨
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

⏰ Timestamp: {info['timestamp']}
📁 File: {HONEYPATH}
🔔 Event: {event_type}

═══ SYSTEM INFORMATION ═══
💻 Hostname: {info['hostname']}
🖥️  OS: {info['os']} {info['os_release']} ({info['architecture']})
📡 Local IP: {info['local_ip']}
🔗 MAC Address: {info['mac_address']}

═══ USER INFORMATION ═══
👤 Username: {info['username']}
🆔 UID/GID: {info['uid']}/{info['gid']}

═══ SYSTEM STATUS ═══
⏱️  Uptime: {info['system_uptime']}
🌐 Active Connections: {info['active_connections']}

═══ TOP PROCESSES ═══
{chr(10).join(f"  • {proc}" for proc in info['top_processes'][:5])}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
⚠️  POTENTIAL SECURITY BREACH DETECTED ⚠️
"""
        return message
    
    def send_discord_alert(self, message):
        """Send alert to Discord via webhook"""
        if not ENABLE_DISCORD or not DISCORD_WEBHOOK_URL or DISCORD_WEBHOOK_URL == "YOUER_DISCORD_WEBHOOK_URL_HERE":
            return
        
        try:
            data = {
                "content": f"@everyone",
                "embeds": [{
                    "title": "🚨 HONEYFILE SECURITY ALERT",
                    "description": message,
                    "color": 15158332,  # Red color
                    "timestamp": datetime.utcnow().isoformat()
                }]
            }
            response = requests.post(DISCORD_WEBHOOK_URL, json=data, timeout=10)
            if response.status_code == 204:
                logging.info("Discord alert sent successfully")
            else:
                logging.error(f"Discord alert failed: {response.status_code}")
        except Exception as e:
            logging.error(f"Error sending Discord alert: {e}")
    
    def send_email_alert(self, subject, message):
        """Send email alert"""
        if not ENABLE_EMAIL:
            return
        
        try:
            msg = MIMEMultipart()
            msg['From'] = EMAIL_FROM
            msg['To'] = EMAIL_TO
            msg['Subject'] = subject
            
            msg.attach(MIMEText(message, 'plain'))
            
            server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT)
            server.starttls()
            server.login(EMAIL_FROM, EMAIL_PASSWORD)
            server.send_message(msg)
            server.quit()
            
            logging.info("Email alert sent successfully")
        except Exception as e:
            logging.error(f"Error sending email alert: {e}")
    
    def handle_event(self, event_type, event):
        """Central event handler with full logging and alerting"""
        if event.src_path == HONEYPATH:
            # Collect system information
            info = self.get_system_info()
            
            # Format messages
            alert_message = self.format_alert_message(event_type, info)
            log_entry = f"ALERT: {event_type} | User: {info['username']} | Host: {info['hostname']} | IP: {info['local_ip']} | MAC: {info['mac_address']}"
            
            # Log to file
            logging.warning(log_entry)
            
            # Print to console
            print(alert_message)
            
            # Send alerts
            self.send_discord_alert(alert_message)
            self.send_email_alert(
                f"🚨 Honeyfile Alert: {event_type}",
                alert_message
            )
    
    def on_modified(self, event):
        self.handle_event("MODIFIED", event)
    
    def on_deleted(self, event):
        self.handle_event("DELETED", event)
    
    def on_moved(self, event):
        self.handle_event("MOVED", event)
    
    def on_created(self, event):
        if event.src_path == HONEYPATH:
            self.handle_event("CREATED", event)

if __name__ == "__main__":
    print("🍯 Enhanced Honeyfile Watcher Starting...")
    print(f"📁 Monitoring: {HONEYPATH}")
    print(f"📝 Log file: {LOGFILE}")
    print(f"🔔 Discord alerts: {'✅ ENABLED' if ENABLE_DISCORD else '❌ DISABLED'}")
    print(f"📧 Email alerts: {'✅ ENABLED' if ENABLE_EMAIL else '❌ DISABLED'}")
    print("\nPress Ctrl+C to stop\n")
    print("="*50)
    
    event_handler = HoneyHandler()
    observer = Observer()
    observer.schedule(event_handler, path=os.path.dirname(HONEYPATH), recursive=False)
    observer.start()
    
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n\n🛑 Stopping honeyfile watcher...")
        observer.stop()
    observer.join()
    print("✅ Watcher stopped cleanly")