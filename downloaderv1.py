import os
import shutil
import time
#import webbrowser
import requests
import sys
import subprocess
import zipfile
import urllib.request
import platform
import yt_dlp
from pathlib import Path
from datetime import datetime
from urllib.parse import urljoin
from Crypto.Cipher import AES
from colorama import Fore, Style

# --- CONFIGURATION ---
MAX_RETIRES = 30
TIMEOUT = 5
VIDEO_DIR = "Videos"

success_downloads = []
fail_downloads = []
total_url = 0

# --- FFMPEG CHECKER ---
def check_ffmpeg():
    try:
        result = subprocess.run(["ffmpeg", "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if result.returncode == 0:
            return shutil.which("ffmpeg")
    except FileNotFoundError:
        pass

    print(f"{Fore.YELLOW}[!] ffmpeg not found. Installing...{Fore.RESET}")
    os_type = platform.system()

    if os_type == "Windows":
        install_dir = Path(os.getenv("LOCALAPPDATA")) / "ffmpeg"
        install_dir.mkdir(exist_ok=True)
        ffmpeg_url = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
        zip_path = install_dir / "ffmpeg.zip"
        urllib.request.urlretrieve(ffmpeg_url, zip_path)
        with zipfile.ZipFile(zip_path, 'r') as z:
            z.extractall(install_dir)
        zip_path.unlink()
        exe_candidates = list(install_dir.glob("ffmpeg-*-essentials_build/bin/ffmpeg.exe"))
        return str(exe_candidates[0]) if exe_candidates else None
    elif os_type == "Darwin":
        if shutil.which("brew") is None:
            os.system('/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"')
        os.system("brew install ffmpeg")
        return shutil.which("ffmpeg")
    return None

# --- VK DOWNLOADER LOGIC ---
def vk_download_engine(urls):
    os.makedirs(VIDEO_DIR, exist_ok=True)
    for url in urls:
        try:
            timestamp_name = datetime.now().strftime("%H%M%S-%d%m%Y")
            ydl_opts = {
                'format': 'best',
                'outtmpl': f'{VIDEO_DIR}/{timestamp_name}.%(ext)s',
                'quiet': False,
                'no_warnings': True,
            }
            print(f"\n{Fore.CYAN}[+] VK Downloading: {url}{Fore.RESET}")
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([url])
            success_downloads.append(f"[VK] → {timestamp_name}.mp4")
        except Exception as e:
            print(f"{Fore.RED}[!] VK Error: {e}{Fore.RESET}")

# --- M3U8 DOWNLOADER LOGIC (Keep Original) ---
def parse_m3u8(session, url):
    res = session.get(url, timeout=TIMEOUT); res.raise_for_status()
    text = res.text
    if "#EXT-X-STREAM-INF" in text:
        lines = [line.strip() for line in text.split("\n") if line and not line.startswith("#")]
        url = urljoin(url, lines[-1])
        res = session.get(url, timeout=TIMEOUT); res.raise_for_status(); text = res.text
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

def download_segment(session, ts_url, seg_path, index, total_ts, decrypt_key=None, iv=None):
    for attempt in range(1, MAX_RETIRES + 1):
        try:
            res = session.get(ts_url, stream=True, timeout=TIMEOUT)
            data = res.content
            if decrypt_key:
                data = AES.new(decrypt_key, AES.MODE_CBC, iv).decrypt(data)
            with open(seg_path, "wb") as f: f.write(data)
            sys.stdout.write(f"\r{Fore.GREEN}[{index}/{total_ts}] Downloading Segment...{Fore.RESET}"); sys.stdout.flush()
            return True
        except:
            if attempt == MAX_RETIRES: raise Exception("Failed TS")
            time.sleep(1)

def m3u8_download_engine(url, ffmpeg_path):
    os.makedirs(VIDEO_DIR, exist_ok=True)
    timestamp_name = datetime.now().strftime("%H%M%S-%d%m%Y")
    output_file = f"{VIDEO_DIR}/{timestamp_name}.mp4"
    session = requests.Session()
    ts_files, base_url, key, iv = parse_m3u8(session, url)
    
    os.makedirs("Segments", exist_ok=True)
    seg_paths = []
    for i, ts_name in enumerate(ts_files):
        ts_url = urljoin(base_url, ts_name)
        seg_path = f"Segments/seg_{i}.ts"
        download_segment(session, ts_url, seg_path, i + 1, len(ts_files), key, iv)
        seg_paths.append(seg_path)

    list_file = "segment_list.txt"
    with open(list_file, "w") as f:
        for seg in seg_paths: f.write(f"file '{seg}'\n")

    subprocess.run([ffmpeg_path, "-f", "concat", "-safe", "0", "-i", list_file, "-c", "copy", output_file], check=True)
    shutil.rmtree("Segments", ignore_errors=True)
    Path(list_file).unlink(missing_ok=True)
    success_downloads.append(f"[m3u8] → {timestamp_name}.mp4")

# --- UI & MENUS ---
def logo():
    return Fore.CYAN + """
 ██████╗  █████╗ ██████╗ ██╗   ██╗██╗  ██╗ ██████╗ ██████╗ ██╗  ██╗
 ██╔══██╗██╔══██╗██╔══██╗╚██╗ ██╔╝██║  ██║██╔═══██╗██╔═══██╗██║ ██╔╝
 ██████╔╝███████║██████╔╝ ╚████╔╝ ███████║██║   ██║██║   ╚═╝█████═╝ 
 ██╔══██╗██╔══██║██╔══██╗  ╚██╔╝  ██╔══██║██║ █ ██║██║     ██╔ ██╗ 
 ██████╔╝██║  ██║██████╔╝   ██║   ██║  ██║██║ ████║██║   ██╗██╔══██╗
 ╚═════╝ ╚═╝  ╚═╝╚═════╝    ╚═╝   ╚═╝  ╚═╝ ╚══╝╚══╝ ╚██████╔╝╚═╝  ╚═╝
                    (Ultimate Downloader Suite v2.0)
    """ + Style.RESET_ALL

def main_menu():
    ffmpeg_path = check_ffmpeg()
    while True:
        os.system('clear' if os.name != 'nt' else 'cls')
        print(logo())
        print(f"{Fore.WHITE}Main Selection:")
        print("[1] VK Video Downloader")
        print("[2] m3u8 HLS Downloader")
        print("[0] Exit")
        
        choice = input(f"\n{Fore.YELLOW}Select Option: {Fore.RESET}")
        
        if choice == '1': vk_menu()
        elif choice == '2': m3u8_menu(ffmpeg_path)
        elif choice == '0': break

def vk_menu():
    while True:
        print(f"\n{Fore.MAGENTA}--- VK Downloader Menu ---")
        print("[1] Single URL")
        print("[2] URLs Download (vk_urls.txt)")
        print("[B] Back to Main Menu")
        sub_choice = input(f"{Fore.YELLOW}Select: {Fore.RESET}").upper()
        
        if sub_choice == '1':
            url = input("Enter VK URL: ").strip()
            if url: vk_download_engine([url])
        elif sub_choice == '2':
            if os.path.exists("vk_urls.txt"):
                with open("vk_urls.txt", "r") as f: urls = [l.strip() for l in f if l.strip()]
                for idx, _ in enumerate(urls):
                    print(f"\n[*] Processing {idx+1}/{len(urls)}")
                    vk_download_engine(urls)
            else: print(f"{Fore.RED}[!] vk_urls.txt not found!{Fore.RESET}")
        elif sub_choice == 'B': break

def m3u8_menu(ffmpeg_path):
    while True:
        print(f"\n{Fore.BLUE}--- m3u8 Downloader Menu ---")
        print("[1] Single URL")
        print("[2] URLs Download (m3u8_urls.txt)")
        print("[B] Back to Main Menu")
        sub_choice = input(f"{Fore.YELLOW}Select: {Fore.RESET}").upper()

        if sub_choice == '1':
            url = input("Enter m3u8 URL: ").strip()
            if url: m3u8_download_engine(url, ffmpeg_path)
        elif sub_choice == '2':
            if os.path.exists("m3u8_urls.txt"):
                with open("m3u8_urls.txt", "r") as f: urls = [l.strip() for l in f if l.strip()]
                for idx, u in enumerate(urls):
                    print(f"\n[*] Processing {idx+1}/{len(urls)}")
                    m3u8_download_engine(u, ffmpeg_path)
            else: print(f"{Fore.RED}[!] m3u8_urls.txt not found!{Fore.RESET}")
        elif sub_choice == 'B': break

if __name__ == '__main__':
    try:
        main_menu()
    except KeyboardInterrupt:
        print(f"\n{Fore.YELLOW}[!] Stopped by user.{Fore.RESET}")