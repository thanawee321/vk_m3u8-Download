import os
import shutil
import time
import threading
#import webbrowser
import requests
import sys
import subprocess
import zipfile
#import urllib.request
import platform
import yt_dlp
from tqdm import tqdm
from pathlib import Path
from datetime import datetime
from urllib.parse import urlparse, urljoin
from Crypto.Cipher import AES
from colorama import Fore, Style

MAX_RETIRES = 30
TIMEOUT = 5
VIDEO_DIR = "Videos"

success_downloads = []
fail_downloads = []
total_url = 0

class ffmpeg_manager:
    @staticmethod
    def urls_files():
        vk_file = "vk_urls.txt"
        m3u8_file = "m3u8_urls.txt"
        if not os.path.exists(vk_file):
            with open(vk_file, "w") as f: 
                pass
        if not os.path.exists(m3u8_file):
            with open(m3u8_file, "w") as f: 
                pass
        return True

    @staticmethod
    def check_ffmpeg():
        ffmpeg_path = shutil.which("ffmpeg")
        if ffmpeg_path:
            try:
                result = subprocess.run([ffmpeg_path, "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if result.returncode == 0:
                    return ffmpeg_path
            except Exception:
                pass

        if platform.system() == "Windows":
            local_appdata = os.getenv("LOCALAPPDATA")
            if local_appdata:
                install_dir = Path(local_appdata) / "ffmpeg"
                exe_candidates = list(install_dir.glob("**/ffmpeg.exe"))
                if exe_candidates:
                    return str(exe_candidates[0])

        return None

    @staticmethod
    def spinner_task(stop_event, message):
        spinner = ['|', '/', '-', '\\']
        idx = 0
        while not stop_event.is_set():
            sys.stdout.write(f"\r{Fore.CYAN}[{spinner[idx % 4]}] {message}...{Fore.RESET}")
            sys.stdout.flush()
            idx += 1
            time.sleep(0.1)
        sys.stdout.write("\r" + " " * (len(message) + 10) + "\r")

    @staticmethod
    def install_ffmpeg():
        os_type = platform.system()
        if os_type == "Windows":
            install_dir = Path(os.getenv("LOCALAPPDATA")) / "ffmpeg"
            install_dir.mkdir(exist_ok=True)
            ffmpeg_url = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
            zip_path = install_dir / "ffmpeg.zip"
            
            response = requests.get(ffmpeg_url, stream=True)
            total_size = int(response.headers.get('content-length', 0))
            
            with open(zip_path, "wb") as f, tqdm(
                total=total_size, unit='B', unit_scale=True, desc=f"{Fore.GREEN}Downloading", ascii=True
            ) as pbar:
                for data in response.iter_content(chunk_size=1024):
                    f.write(data)
                    pbar.update(len(data))

            print(f"{Fore.YELLOW}[*] Extracting file and install...{Fore.RESET}")
            with zipfile.ZipFile(zip_path, 'r') as z:
                z.extractall(install_dir)
            zip_path.unlink()
            
            exe_candidates = list(install_dir.glob("ffmpeg-*-essentials_build/bin/ffmpeg.exe"))
            print(f"{Fore.GREEN}[+] ffmpeg installation process finished.{Fore.RESET}")
            return str(exe_candidates[0]) if exe_candidates else None
        else:
            stop_event = threading.Event()
            msg = "Installing ffmpeg via Package Manager"
            t = threading.Thread(target=ffmpeg_manager.spinner_task, args=(stop_event, msg))
            t.start()
            try:
                if os_type == "Darwin":
                    if shutil.which("brew") is None:
                        os.system('/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" > /dev/null 2>&1')
                    os.system("brew install ffmpeg > /dev/null 2>&1")
                elif os_type == "Linux":
                    managers = ["apt", "zypper", "dnf", "yum", "pacman"]
                    for mgr in managers:
                        if shutil.which(mgr):
                            cmd = f"sudo {mgr} install -y ffmpeg > /dev/null 2>&1"
                            if mgr == "apt": cmd = f"sudo apt update > /dev/null 2>&1 && {cmd}"
                            os.system(cmd)
                            break
            finally:
                stop_event.set()
                t.join()
                print(f"{Fore.GREEN}[+] ffmpeg installation process finished.{Fore.RESET}")
            return shutil.which("ffmpeg")

class VKDownloader:
    @staticmethod
    def vk_download_engine(urls):
        os.makedirs(VIDEO_DIR, exist_ok=True)
        idx=0
        for url in urls:
            idx+=1
            try:
                unique_timestamp = datetime.now().strftime("%H%M%S-%d%m%Y-%f")
                ydl_opts = {
                'format': 'best',
                'outtmpl': f'{VIDEO_DIR}/{unique_timestamp}.%(ext)s',
                'quiet': False,
                'no_warnings': True,
            }
                print(f"\n{Fore.CYAN}[{idx}/{len(urls)}] VK Downloading : {url}{Fore.RESET}")
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    ydl.download([url])
                success_downloads.append(f"[VK] → {url} → {unique_timestamp}.mp4")
            except Exception as e:
                print(f"{Fore.RED}[!] VK Error: {e}{Fore.RESET}")
                fail_downloads.append(url)

class m3u8Downloader:
    @staticmethod
    def parse_m3u8(session, url):
        res = session.get(url, timeout=TIMEOUT)
        res.raise_for_status()
        text = res.text
        if "#EXT-X-STREAM-INF" in text:
            lines = [line.strip() for line in text.split("\n") if line and not line.startswith("#")]
            url = urljoin(url, lines[-1])
            res = session.get(url, timeout=TIMEOUT)
            res.raise_for_status()
            text = res.text
            
        key, iv, ts_files = None, None, []
        for line in text.split("\n"):
            line = line.strip()
            if line.startswith("#EXT-X-KEY"):
                if 'URI="' in line:
                    uri_part = line.split('URI="')[1].split('"')[0]
                    key_url = urljoin(url, uri_part)
                    key = session.get(key_url, timeout=TIMEOUT).content
                    iv = bytes.fromhex(line.split("IV=")[1].split(",")[0].replace("0x", "")) if "IV=" in line else key[:16]
            elif line and not line.startswith("#"):
                ts_files.append(line)
        return ts_files, url, key, iv

    @staticmethod
    def download_segment(session, ts_url, seg_path, index, total_ts, decrypt_key=None, iv=None):
        for attempt in range(1, MAX_RETIRES + 1):
            try:
                res = session.get(ts_url, stream=True, timeout=TIMEOUT)
                res.raise_for_status()
                data = res.content
                if decrypt_key:
                    data = AES.new(decrypt_key, AES.MODE_CBC, iv).decrypt(data)
                with open(seg_path, "wb") as f: 
                    f.write(data)
                sys.stdout.write(f"\r{Fore.GREEN}[{index}/{total_ts}] Downloading Segment...{Fore.RESET}")
                sys.stdout.flush()
                return True
            except:
                if attempt == MAX_RETIRES: raise Exception("Failed TS")
                time.sleep(1)

    @staticmethod
    def m3u8_download_engine(urls, ffmpeg_path):
        os.makedirs(VIDEO_DIR, exist_ok=True)
        idx_urls=0
        for url in urls:
            idx_urls+=1
            unique_timestamp = datetime.now().strftime("%H%M%S-%d%m%Y-%f")
            output_file = f"{VIDEO_DIR}/{unique_timestamp}.mp4"
        
            session = requests.Session()
            # FIXED: ป้องกัน 403 Forbidden ด้วย Headers จาก Code เก่า
            parsed_url = urlparse(url)
            session.headers.update({
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
                "Referer": f"{parsed_url.scheme}://{parsed_url.netloc}/",
                "Accept": "*/*"
            })

            try:
                ts_files, base_url, key, iv = m3u8Downloader.parse_m3u8(session, url)
                os.makedirs("Segments", exist_ok=True)
                seg_paths = []
            
                print(f"\n{Fore.CYAN}[{idx_urls}/{len(urls)}] M3U8 Downloading : {url}{Fore.RESET}")
                for idx, ts_name in enumerate(ts_files):
                    ts_url = urljoin(base_url, ts_name)
                    seg_path = f"Segments/seg_{idx}.ts"
                    # IV Handling: ถ้าไม่มี IV ให้สร้างจากลำดับ (Logic เสริมจาก Code เก่า)
                    current_iv = iv if iv else (idx).to_bytes(16, byteorder='big')
                    m3u8Downloader.download_segment(session, ts_url, seg_path, idx + 1, len(ts_files), key, current_iv)
                    seg_paths.append(seg_path)

                list_file = "segment_list.txt"
                with open(list_file, "w") as f:
                    for seg in seg_paths: f.write(f"file '{seg}'\n")

                print(f"\n{Fore.BLUE}[*] Merging with ffmpeg...{Fore.RESET}")
                subprocess.run([ffmpeg_path, "-f", "concat", "-safe", "0", "-i", list_file, "-c", "copy", output_file], 
                            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            
                shutil.rmtree("Segments", ignore_errors=True)
                Path(list_file).unlink(missing_ok=True)
                print(f"{Fore.GREEN}[+] SUCCESS: {output_file}{Fore.RESET}")
                success_downloads.append(f"[m3u8] → {url} → {unique_timestamp}.mp4")
            
            except Exception as e:
                print(f"{Fore.RED}[!] m3u8 Error: {e}{Fore.RESET}")
                fail_downloads.append(url)

class Credits:
    @staticmethod
    def logo():
        logo_lines = [
        " ██████╗    █████╗   ██████╗  ██╗   ██╗ ██╗  ██╗  ██████╗   ██████╗  ██╗  ██╗",
        " ██╔══██╗  ██╔══██╗  ██╔══██╗ ╚██╗ ██╔╝ ██║  ██║ ██╔═══██╗ ██╔═══██╗ ██║ ██╔╝",
        " ██████╔╝  ███████║  ██████╔╝  ╚████╔╝  ███████║ ██║   ██║ ██║   ╚═╝ █████═╝ ",
        " ██╔══██╗  ██╔══██║  ██╔══██╗   ╚██╔╝   ██╔══██║ ██║ █ ██║ ██║       ██╔ ██╗ ",
        " ██████╔╝  ██║  ██║  ██████╔╝    ██║    ██║  ██║ ██║ ████║ ██║   ██╗ ██╔══██╗",
        " ╚═════╝   ╚═╝  ╚═╝  ╚═════╝     ╚═╝    ╚═╝  ╚═╝ ╚══╝╚══╝ ╚██████╔╝ ╚═╝  ╚═╝",
        "                                                 (vk,m3u8 Downloader V.2.3.1)"
        ]
        return "\n".join([Fore.BLUE + line + Style.RESET_ALL for line in logo_lines]) + "\n"
    
    @staticmethod
    def infomation():
        width = 60
        version = "2.3.1"
        dev_by = "BabyH@ck"
        facebook = "https://www.facebook.com/thanawee321"
        youtube = "https://www.youtube.com/@BabyHackSenior" 
        results = []
        edge = "+" + Fore.WHITE
        results.append(edge * width)
        results.append(edge + " " * (width - 2) + edge)
        title_text = f"\tvk,m3u8 Downloader Tool".ljust(width - 8)
        v_text = f" Version       : {version}".ljust(width - 2)
        dev_text = f" DevBy         : {dev_by}".ljust(width - 2)
        fb_text = f" Facebook      : {facebook}".ljust(width - 2)
        yt_text = f" Organization  : {youtube}".ljust(width - 2)
        results.append(edge + title_text + edge)
        results.append(edge + v_text + edge)
        results.append(edge + dev_text + edge)
        results.append(edge + fb_text + edge)
        results.append(edge + yt_text + edge)
        results.append(edge + " " * (width - 2) + edge)
        results.append(edge + " " * (width - 2) + edge)
        results.append(edge * width + Fore.RESET)
        return Credits.logo() + "\n" + "\n".join(results) + "\n"
    
    @staticmethod
    def about():
        print("Features : support os Windows,MacOS and Linux etc... auto ffmpeg installer, batch downloading, and more!")
        print("Developed by: BabyH@ck")
        print("Facebook : https://www.facebook.com/thanawee321")
        print("Organization : https://www.youtube.com/@BabyHackSenior")

def main():
    while True:
        os.system('clear' if os.name != 'nt' else 'cls')
        print(Credits.infomation())
        print(f"{Fore.WHITE}Main Selection:")
        print("[1] VK Downloader")
        print("[2] m3u8 Downloader")
        print("[3] About")
        print("[0] Exit")
        
        choice = input(f"\n{Fore.YELLOW}Select Option: {Fore.RESET}")
        
        if choice == '1': vk_menu()
        elif choice == '2': m3u8_menu(ffmpeg_path)
        elif choice == '3': Credits.about(); os.system('pause' if os.name == 'nt' else 'read -n 1 -s -r -p "Press any key to continue..."')
        elif choice == '0': break

def vk_menu():
    while True:
        os.system('clear' if os.name != 'nt' else 'cls')
        print(Credits.infomation())
        print(f"\n--- VK Downloader Menu ---")
        print("[1] Single URL")
        print("[2] URLs Download (vk_urls.txt)")
        print("[0] Back to Main Menu")
        sub_choice = input(f"{Fore.YELLOW}Select: {Fore.RESET}").upper()
        
        if sub_choice == '1':
            url = input("Enter VK URL: ").strip()
            if url: 
                VKDownloader.vk_download_engine([url])
                os.system('pause' if os.name == 'nt' else 'read -n 1 -s -r -p "Press any key to continue..."')
        elif sub_choice == '2':
            if os.path.exists("vk_urls.txt"):
                with open("vk_urls.txt", "r") as f: 
                    urls = [l.strip() for l in f if l.strip()]
                VKDownloader.vk_download_engine(urls)
                os.system('pause' if os.name == 'nt' else 'read -n 1 -s -r -p "Press any key to continue..."')
            else: 
                print(f"{Fore.YELLOW}[!] vk_urls.txt not found. Created!{Fore.RESET}")
                os.system('pause' if os.name == 'nt' else 'read -n 1 -s -r -p "Press any key to continue..."')
        elif sub_choice == '0': break

def m3u8_menu(ffmpeg_path):
    while True:
        os.system('clear' if os.name != 'nt' else 'cls')
        print(Credits.infomation())
        print(f"\n--- m3u8 Downloader Menu ---")
        print("[1] Single URL")
        print("[2] URLs Download (m3u8_urls.txt)")
        print("[0] Back to Main Menu")
        sub_choice = input(f"{Fore.YELLOW}Select: {Fore.RESET}").upper()

        if sub_choice == '1':
            url = input("Enter m3u8 URL: ").strip()
            if url: 
                m3u8Downloader.m3u8_download_engine(url, ffmpeg_path)
                os.system('pause' if os.name == 'nt' else 'read -n 1 -s -r -p "Press any key to continue..."')
        elif sub_choice == '2':
            if os.path.exists("m3u8_urls.txt"):
                with open("m3u8_urls.txt", "r") as f: 
                    urls = [l.strip() for l in f if l.strip()]
                """for idx, u in enumerate(urls):
                    print(f"\n[*] Processing {idx+1}/{len(urls)}")"""
                m3u8Downloader.m3u8_download_engine(urls, ffmpeg_path)
                os.system('pause' if os.name == 'nt' else 'read -n 1 -s -r -p "Press any key to continue..."')
            else: 
                print(f"{Fore.YELLOW}[!] m3u8_urls.txt not found. Created!{Fore.RESET}")
                os.system('pause' if os.name == 'nt' else 'read -n 1 -s -r -p "Press any key to continue..."')
        elif sub_choice == '0': break

if __name__ == "__main__":
    print("[*] Resource checking...")
    ffmpeg_path = ffmpeg_manager.check_ffmpeg()
    ffmpeg_manager.urls_files()
    if not ffmpeg_path:
        print(f"{Fore.YELLOW}[!] ffmpeg not found. Attempting to Download and install{Fore.RESET}")
        ffmpeg_path = ffmpeg_manager.install_ffmpeg()
        if not ffmpeg_path:
            print(f"{Fore.RED}[!] Failed to install ffmpeg. Please install it manually and rerun the program.{Fore.RESET}")
            sys.exit(1)
    main()