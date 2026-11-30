import hashlib
import json
import logging
import os
import re
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

# ======================= 1. ENVIRONNEMENT, JOURNAUX & POLICES ==========================

DEBUG = False
if DEBUG:
    os.environ['KIVY_LOG_LEVEL'] = 'info'
    os.environ['KIVY_NO_CONSOLELOG'] = '0'
else:
    os.environ['KIVY_LOG_LEVEL'] = 'error'
    os.environ['KIVY_NO_CONSOLELOG'] = '1'

APP_NAME = 'MagPro Scale'
APP_VERSION = '8.1.0'
APP_YEAR = '2027'
API_PORT = 5000
DEFAULT_STICKER_SIZE = '40x20'
VALID_STICKER_SIZES = ('40x20', '45x35', '60x40')
CACHE_TTL_DAYS = 30
CACHE_TTL_SECONDS = CACHE_TTL_DAYS * 86400

BOT_TOKEN = 'GITHUB_SECRET_TELEGRAM_BOT_TOKEN'
MASTER_ADMIN_ID = 'GITHUB_SECRET_TELEGRAM_ADMIN_ID'
CRASH_LOG_FILE = 'crash_log.txt'


def log_crash(msg: str, level: str = 'ERROR'):
    if level not in ('WARNING', 'ERROR', 'CRITICAL'):
        return
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    formatted_msg = f'[{timestamp}] [{level}] {msg}\n'
    log_path = CRASH_LOG_FILE
    try:
        if not os.path.isabs(log_path):
            data_dir = ''
            app_cls = globals().get('MDApp')
            running = app_cls.get_running_app() if app_cls is not None else None
            if running is not None:
                data_dir = getattr(running, 'data_dir', '') or getattr(running, 'user_data_dir', '') or ''
            if not data_dir and ('ANDROID_ARGUMENT' in os.environ or 'android' in sys.modules):
                try:
                    from jnius import autoclass
                    PythonActivity = autoclass('org.kivy.android.PythonActivity')
                    activity = PythonActivity.mActivity
                    if activity is not None:
                        data_dir = activity.getFilesDir().getAbsolutePath()
                except Exception:
                    pass
            if data_dir:
                log_path = os.path.join(data_dir, os.path.basename(CRASH_LOG_FILE))
        parent_dir = os.path.dirname(log_path)
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)
    except Exception:
        pass
    try:
        if os.path.exists(log_path) and os.path.getsize(log_path) > 1024 * 1024:
            os.remove(log_path)
    except Exception:
        pass
    try:
        with open(log_path, 'a', encoding='utf-8') as f:
            f.write(formatted_msg)
    except Exception:
        pass


try:
    from kivy.config import Config
    Config.set('graphics', 'width', '400')
    Config.set('graphics', 'height', '800')
    if DEBUG:
        Config.set('kivy', 'log_level', 'info')
        Config.set('kivy', 'log_enable', 1)
    else:
        Config.set('kivy', 'log_level', 'error')
        Config.set('kivy', 'log_enable', 0)
    Config.write()

    import requests
    from requests.adapters import HTTPAdapter
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    if not DEBUG:
        logging.getLogger('urllib3').setLevel(logging.CRITICAL)
        logging.getLogger('requests').setLevel(logging.CRITICAL)

    import arabic_reshaper
    from bidi.algorithm import get_display
    from kivy.animation import Animation
    from kivy.clock import Clock, mainthread
    from kivy.core.clipboard import Clipboard
    from kivy.core.text import LabelBase
    from kivy.core.window import Window
    from kivy.graphics import Color, Line, RoundedRectangle
    from kivy.lang import Builder
    from kivy.metrics import dp
    from kivy.properties import BooleanProperty, ObjectProperty, StringProperty
    from kivy.storage.jsonstore import JsonStore
    from kivy.uix.recycleview import RecycleView
    from kivy.uix.recycleview.views import RecycleDataViewBehavior
    from kivy.utils import platform
    from kivymd import fonts_path
    from kivymd.app import MDApp
    from kivymd.uix.bottomnavigation import MDBottomNavigation, MDBottomNavigationItem
    from kivymd.uix.boxlayout import MDBoxLayout
    from kivymd.uix.button import MDIconButton
    from kivymd.uix.card import MDCard, MDSeparator
    from kivymd.uix.dialog import MDDialog
    from kivymd.uix.fitimage import FitImage
    from kivymd.uix.floatlayout import MDFloatLayout
    from kivymd.uix.gridlayout import MDGridLayout
    from kivymd.uix.label import MDIcon, MDLabel
    from kivymd.uix.screen import MDScreen
    from kivymd.uix.screenmanager import MDScreenManager
    from kivymd.uix.scrollview import MDScrollView
    from kivymd.uix.textfield import MDTextField
except Exception:
    log_crash(f'Import Error: {traceback.format_exc()}', 'CRITICAL')
    sys.exit(1)

APP_DIR = os.path.dirname(os.path.abspath(__file__))


def _register_fonts():
    candidates = ('font.ttf', os.path.join(APP_DIR, 'font.ttf'))
    for candidate in candidates:
        if os.path.isfile(candidate):
            try:
                for fname in ('ArabicFont', 'Roboto', 'RobotoMedium', 'RobotoBold'):
                    LabelBase.register(name=fname, fn_regular=candidate, fn_bold=candidate)
                return True
            except Exception as e:
                log_crash(f'Error registering font ({candidate}): {e}', 'WARNING')
    fb_reg = os.path.join(fonts_path, 'Roboto-Regular.ttf')
    fb_bold = os.path.join(fonts_path, 'Roboto-Bold.ttf')
    try:
        LabelBase.register(name='ArabicFont', fn_regular=fb_reg, fn_bold=fb_bold)
    except Exception:
        LabelBase.register(name='ArabicFont', fn_regular=None, fn_bold=None)
    return False


_register_fonts()

_DEFAULT_RESHAPER = arabic_reshaper.ArabicReshaper(
    configuration={
        'delete_harakat': True,
        'support_ligatures': True,
        'use_unshaped_instead_of_isolated': True,
    }
)
_INPUT_RESHAPER = arabic_reshaper.ArabicReshaper(
    configuration={
        'delete_harakat': True,
        'support_ligatures': False,
        'use_unshaped_instead_of_isolated': True,
    }
)
_AR_ANTI_LIGATURE = '\u200c'
_AR_LAM_ALEF_RE = re.compile('([لﻝﻞﻟﻠ])([آأإاٱﭐﭑﺁﺂﺃﺄﺇﺈﺍﺎ])')
_AR_RAW_RE = re.compile('[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff]')


def ar_visual(text, shaper=None) -> str:
    if text is None:
        return ''
    if not isinstance(text, str):
        text = str(text)
    if not text or not _AR_RAW_RE.search(text):
        return text
    try:
        visual = get_display((shaper or _DEFAULT_RESHAPER).reshape(text))
        return _AR_LAM_ALEF_RE.sub(lambda m: m.group(1) + _AR_ANTI_LIGATURE + m.group(2), visual)
    except Exception:
        return text

# ========================= 2. LICENCE, STOCKAGE LOCAL & UTILITAIRES MÉTIER ==================================


def get_device_id() -> str:
    try:
        from kivy.utils import platform as _plat
        if _plat == 'android':
            from jnius import autoclass
            PythonActivity = autoclass('org.kivy.android.PythonActivity')
            content_resolver = PythonActivity.mActivity.getContentResolver()
            Secure = autoclass('android.provider.Settings$Secure')
            android_id = Secure.getString(content_resolver, Secure.ANDROID_ID)
            return str(android_id) if android_id else 'ANDROID_NO_ID'
        return 'PC_SCALE_DEV_ID'
    except Exception:
        return 'UNKNOWN_ID'


def generate_expected_key(device_id: str) -> str:
    salt = f'magpro_scale_mobile_v7_secure_salt_{device_id}'
    return hashlib.sha256(salt.encode('utf-8')).hexdigest()


def is_weighable_unit(unit_raw: str) -> bool:
    u = str(unit_raw or '').lower().strip()
    if not u:
        return False
    if u in ('kg', 'g', 'l', 'kilo', 'gramme', 'kilogramme', 'litre', 'كغ', 'غرام', 'لتر'):
        return True
    if any(tok in u for tok in ('kg', 'gram', 'kilo', 'litre', 'كغ', 'غرام', 'لتر')):
        return True
    return bool(re.search(r'(?:^|[\s\d])(g|l)(?:$|[\s])', u))


def is_valid_image_bytes(raw: bytes) -> bool:
    if not raw or len(raw) <= 64:
        return False
    if raw.startswith(b'\xff\xd8\xff'):
        return True
    if raw.startswith(b'\x89PNG\r\n\x1a\n'):
        return True
    if raw.startswith((b'GIF87a', b'GIF89a', b'BM')):
        return True
    if raw[:4] == b'RIFF' and raw[8:12] == b'WEBP':
        return True
    return False


def load_safe_store(data_dir: str, filename: str) -> JsonStore:
    path = os.path.join(data_dir, filename)
    try:
        return JsonStore(path)
    except Exception:
        try:
            if os.path.exists(path):
                os.remove(path)
        except Exception:
            pass
        try:
            return JsonStore(path)
        except Exception:
            import tempfile
            return JsonStore(os.path.join(tempfile.gettempdir(), f'fallback_{filename}'))

# ================ 3. CLIENT HTTP / API UNIFIÉ (PIN AUTOMATIQUE & GESTION D'ERREURS) ==========================


class ApiClient:

    @staticmethod
    def _clean_host(host: str) -> str:
        return str(host or '').strip().rstrip('/').replace('https://', '').replace('http://', '').split('/')[0].strip()

    @classmethod
    def is_valid_host(cls, host: str) -> bool:
        clean = cls._clean_host(host)
        if not clean:
            return False
        if re.search(r'[a-zA-Z]', clean):
            host_only = clean.split(':')[0]
            return '.' in host_only or host_only.lower() == 'localhost'
        try:
            import socket
            host_only = clean.split(':')[0]
            socket.inet_aton(host_only)
            return True
        except Exception:
            return False

    @classmethod
    def candidate_urls(cls, local_ip: str, ext_ip: str, path: str) -> list:
        urls = []
        raw_ext = str(ext_ip or '').strip()
        raw_loc = str(local_ip or '').strip()
        clean_ext = cls._clean_host(raw_ext)
        clean_loc = cls._clean_host(raw_loc)
        p = path if path.startswith('/') else f'/{path}'

        def _append_unique(url: str):
            if url and url not in urls:
                urls.append(url)

        if clean_loc:
            if re.search(r'[a-zA-Z]', clean_loc):
                if ':' in clean_loc:
                    scheme = 'http://' if raw_loc.startswith('http://') else 'https://'
                    _append_unique(f'{scheme}{clean_loc}{p}')
                else:
                    _append_unique(f'https://{clean_loc}{p}')
                    _append_unique(f'http://{clean_loc}{p}')
            elif ':' in clean_loc:
                _append_unique(f'http://{clean_loc}{p}')
            else:
                _append_unique(f'http://{clean_loc}:{API_PORT}{p}')
                _append_unique(f'http://{clean_loc}{p}')

        if clean_ext:
            if re.search(r'[a-zA-Z]', clean_ext):
                if ':' in clean_ext:
                    scheme = 'http://' if raw_ext.startswith('http://') else 'https://'
                    _append_unique(f'{scheme}{clean_ext}{p}')
                else:
                    _append_unique(f'https://{clean_ext}{p}')
                    _append_unique(f'http://{clean_ext}{p}')
            elif ':' in clean_ext:
                _append_unique(f'http://{clean_ext}{p}')
            else:
                _append_unique(f'http://{clean_ext}:{API_PORT}{p}')
                _append_unique(f'http://{clean_ext}{p}')

        return urls

    @staticmethod
    def build_headers(pin: str = None, extra: dict = None) -> dict:
        headers = {
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'User-Agent': f'MagProScale/{APP_VERSION}',
        }
        if pin is None:
            app = MDApp.get_running_app()
            if app and getattr(app, 'store', None) and app.store.exists('config'):
                pin = str(app.store.get('config').get('server_pin', '') or '').strip()
        if pin:
            headers['X-Server-PIN'] = str(pin).strip()
        if extra:
            headers.update(extra)
        return headers

    @staticmethod
    def extract_http_error(resp) -> str:
        status_code = getattr(resp, 'status_code', 0)
        if status_code == 403:
            return 'Accès refusé : Code PIN serveur incorrect.'
        if status_code == 401:
            return 'Identifiants utilisateur incorrects.'
        if status_code == 404:
            return 'Service ou produit introuvable sur le serveur.'
        if status_code in (502, 503, 504):
            return 'Le serveur distant est temporairement indisponible.'
        try:
            err_json = resp.json()
            srv_msg = err_json.get('message') or err_json.get('error')
            if srv_msg:
                return str(srv_msg)
        except Exception:
            pass
        if status_code >= 500:
            return 'Erreur interne du serveur.'
        return 'Échec de la communication avec le serveur.'

# ====================== 4. LANGAGE KV & WIDGETS PERSONNALISÉS ===============================


KV_TEMPLATE = """
<ProductItem>:
    orientation: 'vertical'
    size_hint_y: None
    height: dp(96)
    padding: 0
    spacing: 0

    MDCard:
        orientation: 'horizontal'
        padding: [dp(12), dp(10)]
        spacing: dp(12)
        radius: [14]
        elevation: 0
        line_color: (0.89, 0.91, 0.94, 1)
        line_width: 1
        ripple_behavior: True
        on_release: root.on_tap()
        md_bg_color: (1, 1, 1, 1)

        MDCard:
            size_hint: None, None
            size: dp(54), dp(54)
            radius: [12]
            elevation: 0
            md_bg_color: (0.93, 0.96, 1, 1)
            line_color: (0.88, 0.91, 0.95, 1)
            line_width: 1
            pos_hint: {'center_y': .5}

            MDFloatLayout:
                MDIcon:
                    icon: "scale"
                    theme_text_color: "Custom"
                    text_color: (0.09, 0.44, 0.84, 1)
                    size_hint: None, None
                    size: dp(32), dp(32)
                    halign: "center"
                    valign: "middle"
                    pos_hint: {'center_x': .5, 'center_y': .5}
                    font_size: '28sp'
                    opacity: 0 if root.image_url else 1

                FitImage:
                    source: root.image_url if root.image_url else ''
                    radius: [11]
                    mipmap: True
                    opacity: 1 if root.image_url else 0
                    pos_hint: {'center_x': .5, 'center_y': .5}

        MDBoxLayout:
            orientation: 'vertical'
            size_hint_y: 1
            spacing: dp(4)

            MDLabel:
                text: root.text_name
                font_style: "Subtitle1"
                bold: True
                size_hint_y: 1
                text_size: self.size
                valign: 'center'
                halign: 'left'
                max_lines: 2
                shorten: False
                font_size: '15sp'
                theme_text_color: "Custom"
                text_color: (0.1, 0.12, 0.16, 1)
                font_name: 'ArabicFont'

            MDBoxLayout:
                orientation: 'horizontal'
                size_hint_y: None
                height: dp(28)
                spacing: dp(8)

                MDLabel:
                    text: root.text_price
                    font_style: "H6"
                    theme_text_color: "Custom"
                    text_color: (0.06, 0.56, 0.24, 1)
                    bold: True
                    size_hint_x: 0.68
                    size_hint_y: 1
                    text_size: self.size
                    valign: 'center'
                    halign: 'left'
                    max_lines: 1
                    font_size: '17sp'
                    font_name: 'ArabicFont'

                MDBoxLayout:
                    size_hint_x: 0.32
                    size_hint_y: None
                    height: dp(26)
                    padding: [dp(6), 0]
                    pos_hint: {'center_y': .5}
                    canvas.before:
                        Color:
                            rgba: (0.91, 0.95, 1, 1)
                        RoundedRectangle:
                            pos: self.pos
                            size: self.size
                            radius: [dp(8)]

                    MDLabel:
                        text: root.text_unit
                        theme_text_color: "Custom"
                        text_color: (0.08, 0.42, 0.78, 1)
                        size_hint_y: 1
                        text_size: self.size
                        halign: 'center'
                        valign: 'center'
                        bold: True
                        max_lines: 1
                        shorten: True
                        shorten_from: 'right'
                        font_size: '11.5sp'
                        font_name: 'ArabicFont'

<ProductRecycleView>:
    viewclass: 'ProductItem'
    RecycleBoxLayout:
        default_size: None, dp(96)
        default_size_hint: 1, None
        size_hint_y: None
        height: self.minimum_height
        orientation: 'vertical'
        spacing: dp(8)
        padding: [dp(12), dp(10), dp(12), dp(12)]
"""


class NoMenuTextField(MDTextField):
    def _show_cut_copy_paste(self, pos, selection, mode=None):
        pass

    def on_double_tap(self):
        pass


class SmartTextField(MDTextField):
    _HARAKAT_RE = re.compile('[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]')

    def __init__(self, **kwargs):
        kwargs.setdefault('font_name', 'ArabicFont')
        kwargs.setdefault('font_name_hint_text', 'ArabicFont')
        kwargs.setdefault('keyboard_suggestions', False)
        self._raw_text = str(kwargs.get('text', '') or '')
        self._logical_cursor = len(self._raw_text)
        self._expected_visual_col = None
        self._updating_display = False
        self._cursor_ev = None
        self.base_direction = 'ltr'
        self.halign = 'left'
        super().__init__(**kwargs)
        self.font_name = 'ArabicFont'
        self.font_name_hint_text = 'ArabicFont'
        self.keyboard_suggestions = False
        if self._raw_text and not self.password:
            self._update_display()
        elif self.password:
            self._expected_visual_col = len(self._raw_text)
        Clock.schedule_once(self._sync_hint_position, 0)

    def _apply_input_filter(self, substring: str, from_undo: bool = False, base_text: str = None, insert_pos: int = None) -> str:
        flt = getattr(self, 'input_filter', None)
        if not flt or not substring:
            return substring
        if callable(flt):
            return flt(substring, from_undo)
        cur_text = self._raw_text if base_text is None else base_text
        pos = len(cur_text) if insert_pos is None else insert_pos
        if flt == 'int':
            out = []
            has_minus = '-' in cur_text
            for idx, ch in enumerate(substring):
                if ch in '0123456789':
                    out.append(ch)
                elif ch == '-' and pos == 0 and not has_minus and idx == 0 and not out:
                    out.append(ch)
                    has_minus = True
            return ''.join(out)
        if flt == 'float':
            out = []
            has_dot = '.' in cur_text
            has_minus = '-' in cur_text
            for idx, ch in enumerate(substring):
                if ch in '0123456789':
                    out.append(ch)
                elif ch == '.' and not has_dot:
                    out.append(ch)
                    has_dot = True
                elif ch == '-' and pos == 0 and not has_minus and idx == 0 and not out:
                    out.append(ch)
                    has_minus = True
            return ''.join(out)
        return substring

    @classmethod
    def _clean_raw_map(cls, raw: str) -> tuple:
        if not cls._HARAKAT_RE.search(raw):
            return raw, None
        clean_chars = []
        clean_to_raw = []
        for idx, ch in enumerate(raw):
            if _INPUT_RESHAPER.reshape(ch):
                clean_chars.append(ch)
                clean_to_raw.append(idx)
        clean_to_raw.append(len(raw))
        return ''.join(clean_chars), clean_to_raw

    @staticmethod
    def _build_bidi_segments(clean_raw: str) -> tuple:
        n = len(clean_raw)
        if n == 0:
            return False, []
        base_rtl = False
        for ch in clean_raw:
            if ('\u0590' <= ch <= '\u08ff') or ('\ufb50' <= ch <= '\ufeff'):
                base_rtl = True
                break
            if ('A' <= ch <= 'Z') or ('a' <= ch <= 'z'):
                base_rtl = False
                break

        classes = []
        for ch in clean_raw:
            if ('A' <= ch <= 'Z') or ('a' <= ch <= 'z'):
                classes.append('L')
            elif '0' <= ch <= '9':
                classes.append('EN')
            elif ('\u0590' <= ch <= '\u08ff') or ('\ufb50' <= ch <= '\ufeff'):
                classes.append('R')
            else:
                classes.append('N')

        for i in range(n):
            if classes[i] == 'N':
                prev_c = classes[i - 1] if i > 0 else None
                next_c = classes[i + 1] if i + 1 < n else None
                if prev_c == 'L' and next_c == 'L':
                    classes[i] = 'L'
                elif clean_raw[i] in '.,/-:' and prev_c == 'EN' and next_c == 'EN':
                    classes[i] = 'EN'

        segments = []
        i = 0
        while i < n:
            if classes[i] == 'L':
                j = i + 1
                while j < n and classes[j] == 'L':
                    j += 1
                segments.append(('LTR', i, j))
                i = j
            elif classes[i] == 'EN':
                j = i + 1
                while j < n and classes[j] == 'EN':
                    j += 1
                segments.append(('LTR', i, j))
                i = j
            else:
                j = i + 1
                while j < n and classes[j] in ('R', 'N'):
                    j += 1
                segments.append(('RTL', i, j))
                i = j

        ordered = list(reversed(segments)) if base_rtl else segments
        placed = []
        cur_v = 0
        for kind, s, e in ordered:
            seg_len = e - s
            placed.append((kind, s, e, cur_v, cur_v + seg_len))
            cur_v += seg_len
        return base_rtl, placed

    @classmethod
    def _visual_to_logical(cls, v_idx: int, raw: str, visual_text: str) -> int:
        if not raw:
            return 0
        v_idx = max(0, min(len(visual_text), int(v_idx)))
        if not _AR_RAW_RE.search(raw):
            return max(0, min(len(raw), v_idx))

        v_clean = sum(1 for ch in visual_text[:v_idx] if ch != _AR_ANTI_LIGATURE)
        clean_raw, clean_to_raw = cls._clean_raw_map(raw)
        n = len(clean_raw)
        if n == 0:
            return 0
        v_clean = max(0, min(n, v_clean))

        _, placed = cls._build_bidi_segments(clean_raw)
        l_clean = n
        for kind, s, e, vs, ve in placed:
            if vs <= v_clean <= ve:
                if kind == 'LTR':
                    if v_clean == vs and vs > 0:
                        continue
                    l_clean = s + (v_clean - vs)
                else:
                    l_clean = e - (v_clean - vs)
                break

        l_clean = max(0, min(n, l_clean))
        return clean_to_raw[l_clean] if clean_to_raw is not None else l_clean

    @classmethod
    def _logical_to_visual(cls, l_idx: int, raw: str, visual_text: str) -> int:
        if not raw or not visual_text:
            return 0
        l_idx = max(0, min(len(raw), int(l_idx)))
        if not _AR_RAW_RE.search(raw):
            return max(0, min(len(visual_text), l_idx))

        clean_raw, clean_to_raw = cls._clean_raw_map(raw)
        n = len(clean_raw)
        if n == 0:
            return 0
        if clean_to_raw is not None:
            l_clean = 0
            for ci, r_pos in enumerate(clean_to_raw):
                if r_pos <= l_idx:
                    l_clean = ci
                else:
                    break
            l_clean = min(n, l_clean)
        else:
            l_clean = l_idx

        _, placed = cls._build_bidi_segments(clean_raw)
        v_clean = 0
        if l_clean == 0:
            for kind, s, e, vs, ve in placed:
                if s == 0:
                    v_clean = ve if kind == 'RTL' else vs
                    break
        else:
            target_c = l_clean - 1
            for kind, s, e, vs, ve in placed:
                if s <= target_c < e:
                    v_clean = (vs + (l_clean - s)) if kind == 'LTR' else (vs + (e - l_clean))
                    break

        if _AR_ANTI_LIGATURE not in visual_text:
            return max(0, min(len(visual_text), v_clean))

        count = 0
        for idx, ch in enumerate(visual_text):
            if count >= v_clean:
                return idx
            if ch != _AR_ANTI_LIGATURE:
                count += 1
        return len(visual_text)

    def _sync_logical_cursor_from_widget(self):
        if self._cursor_ev is not None:
            return
        cur_v = self.cursor_index()
        if self._expected_visual_col is not None and cur_v == self._expected_visual_col:
            return
        if self._expected_visual_col is None and not self.focus:
            return
        self._logical_cursor = self._visual_to_logical(cur_v, self._raw_text, self.text or '')

    def _get_logical_selection_range(self):
        if not getattr(self, 'selection_text', ''):
            return None
        s_from = self.selection_from
        s_to = self.selection_to
        if s_from == s_to:
            return None
        v_a = min(s_from, s_to)
        v_b = max(s_from, s_to)
        if v_a == 0 and v_b >= len(self.text):
            return 0, len(self._raw_text)
        l_a = self._visual_to_logical(v_a, self._raw_text, self.text or '')
        l_b = self._visual_to_logical(v_b, self._raw_text, self.text or '')
        return min(l_a, l_b), max(l_a, l_b)

    def set_raw_value(self, value: str):
        raw = str(value or '')
        if not self.password and getattr(self, 'input_filter', None):
            raw = self._apply_input_filter(raw, False, base_text='', insert_pos=0)
        self._raw_text = raw
        self._logical_cursor = len(self._raw_text)
        if self.password:
            self._updating_display = True
            try:
                self.text = self._raw_text
                self._expected_visual_col = len(self.text)
            finally:
                self._updating_display = False
            Clock.schedule_once(self._sync_hint_position, 0)
        else:
            self._update_display()

    def insert_text(self, substring, from_undo=False):
        if self.password:
            super().insert_text(substring, from_undo=from_undo)
            self._raw_text = self.text or ''
            self._logical_cursor = self.cursor_index()
            self._expected_visual_col = self._logical_cursor
            return
        if not substring:
            return
        sel = self._get_logical_selection_range()
        if sel is not None:
            lo, hi = sel
            base = self._raw_text[:lo] + self._raw_text[hi:]
            pos = lo
            self.cancel_selection()
        else:
            self._sync_logical_cursor_from_widget()
            pos = max(0, min(len(self._raw_text), self._logical_cursor))
            base = self._raw_text

        filtered = self._apply_input_filter(substring, from_undo, base_text=base, insert_pos=pos)
        if not filtered:
            if sel is not None:
                self._raw_text = base
                self._logical_cursor = pos
                self._update_display()
            return
        self._raw_text = base[:pos] + filtered + base[pos:]
        self._logical_cursor = pos + len(filtered)
        self._update_display()

    def do_backspace(self, from_undo=False, mode='bkspc'):
        if self.password:
            super().do_backspace(from_undo=from_undo, mode=mode)
            self._raw_text = self.text or ''
            self._logical_cursor = self.cursor_index()
            self._expected_visual_col = self._logical_cursor
            return
        if not self._raw_text:
            return
        sel = self._get_logical_selection_range()
        if sel is not None:
            lo, hi = sel
            self.cancel_selection()
            self._raw_text = self._raw_text[:lo] + self._raw_text[hi:]
            self._logical_cursor = lo
            self._update_display()
            return

        self._sync_logical_cursor_from_widget()
        pos = max(0, min(len(self._raw_text), self._logical_cursor))
        if mode == 'del':
            if pos >= len(self._raw_text):
                return
            self._raw_text = self._raw_text[:pos] + self._raw_text[pos + 1:]
            self._logical_cursor = pos
        else:
            if pos <= 0:
                return
            self._raw_text = self._raw_text[:pos - 1] + self._raw_text[pos:]
            self._logical_cursor = pos - 1
        self._update_display()

    def _update_display(self):
        self._updating_display = True
        try:
            self.text = ar_visual(self._raw_text, _INPUT_RESHAPER) if self._raw_text else ''
            self._update_alignment(self._raw_text)
        finally:
            self._updating_display = False
        target_v = self._logical_to_visual(self._logical_cursor, self._raw_text, self.text)
        self._expected_visual_col = target_v
        if self._cursor_ev:
            self._cursor_ev.cancel()
        self._cursor_ev = Clock.schedule_once(lambda dt, tv=target_v: self._apply_visual_cursor(tv), 0)
        Clock.schedule_once(self._sync_hint_position, 0)

    def _apply_visual_cursor(self, target_v: int):
        self._cursor_ev = None
        safe_v = max(0, min(len(self.text), int(target_v)))
        self._expected_visual_col = safe_v
        try:
            self.cursor = self.get_cursor_from_index(safe_v)
        except Exception:
            pass

    def _sync_hint_position(self, dt=0):
        if self.text and not self.focus:
            parent_on_text = getattr(super(), 'on_text', None)
            if callable(parent_on_text):
                parent_on_text(self, self.text)
            set_text_fn = getattr(self, 'set_text', None)
            if callable(set_text_fn):
                set_text_fn(self, self.text)
            set_labels_fn = getattr(self, 'set_objects_labels', None)
            if callable(set_labels_fn):
                set_labels_fn()

    def on_size(self, *args):
        parent_on_size = getattr(super(), 'on_size', None)
        if callable(parent_on_size):
            parent_on_size(*args)
        if self.text:
            Clock.schedule_once(self._sync_hint_position, 0)

    def _set_cursor_to_end(self, dt):
        self._cursor_ev = None
        target_v = self._logical_to_visual(len(self._raw_text), self._raw_text, self.text)
        self._expected_visual_col = target_v
        try:
            self.cursor = self.get_cursor_from_index(target_v)
        except Exception:
            pass

    def _update_alignment(self, text: str):
        if not text:
            self.halign = 'left'
            self.base_direction = 'ltr'
            return
        has_arabic = bool(_AR_RAW_RE.search(text))
        self.halign = 'right' if has_arabic else 'left'
        self.base_direction = 'rtl' if has_arabic else 'ltr'

    def on_password(self, instance, value):
        parent_on_pw = getattr(super(), 'on_password', None)
        if callable(parent_on_pw):
            parent_on_pw(instance, value)
        if not value:
            self._raw_text = self.text or ''
            self._logical_cursor = self.cursor_index()
            self._expected_visual_col = self._logical_cursor

    def get_value(self) -> str:
        if self.password:
            return self.text or self._raw_text
        if not self._raw_text and self.text:
            return self.text
        return self._raw_text

    def clear(self):
        self.set_raw_value('')

    def on_text(self, instance, value):
        parent_on_text = getattr(super(), 'on_text', None)
        if callable(parent_on_text):
            parent_on_text(instance, value)
        if self._updating_display:
            return
        if self.password:
            self._raw_text = value or ''
            self._logical_cursor = len(self._raw_text)
            return
        if value == '' and self._raw_text != '':
            self._raw_text = ''
            self._logical_cursor = 0
            self._expected_visual_col = 0
            self._update_alignment('')


class ProductItem(RecycleDataViewBehavior, MDBoxLayout):
    text_name = StringProperty('')
    text_price = StringProperty('')
    text_unit = StringProperty('KG')
    image_url = StringProperty('')
    product_data = ObjectProperty(None, allownone=True)

    def refresh_view_attrs(self, rv, index, data):
        self.text_name = data.get('text_name', '')
        self.text_price = data.get('text_price', '')
        self.text_unit = data.get('text_unit', 'KG')
        img_url = data.get('image_url', '')
        if img_url and not os.path.isfile(img_url):
            img_url = ''
        self.image_url = img_url
        self.product_data = data.get('product_data')
        return super().refresh_view_attrs(rv, index, data)

    def on_tap(self):
        if self.product_data:
            app = MDApp.get_running_app()
            if app:
                app.select_product(self.product_data)


class ProductRecycleView(RecycleView):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.data = []
        self.loading_lock = False
        self._restoring_scroll = False
        self._scroll_gen = 0
        self.do_scroll_x = False
        self.do_scroll_y = True
        self.scroll_type = ['bars', 'content']
        self.bar_width = dp(6)
        self.scroll_distance = dp(8)
        self.scroll_timeout = 150
        self.scroll_wheel_distance = dp(72)
        Clock.schedule_once(self._configure_scroll_effect, 0)

    def _configure_scroll_effect(self, dt=0):
        if hasattr(self, 'effect_y') and self.effect_y:
            self.effect_y.friction = 0.08
            if hasattr(self.effect_y, 'min_velocity'):
                self.effect_y.min_velocity = dp(8)

    def on_scroll_move(self, touch):
        res = super().on_scroll_move(touch)
        self._clamp_velocity()
        return res

    def on_touch_up(self, touch):
        res = super().on_touch_up(touch)
        self._clamp_velocity()
        return res

    def _clamp_velocity(self):
        if hasattr(self, 'effect_y') and self.effect_y:
            max_v = dp(3200)
            vel = getattr(self.effect_y, 'velocity', 0)
            if vel > max_v:
                self.effect_y.velocity = max_v
            elif vel < -max_v:
                self.effect_y.velocity = -max_v

    def on_scroll_y(self, instance, value):
        if getattr(self, '_restoring_scroll', False):
            return
        app = MDApp.get_running_app()
        if not app:
            return
        if (
            value <= 0.15
            and not self.loading_lock
            and not getattr(app, '_is_loading_more_products', False)
            and len(self.data) >= 15
        ):
            if getattr(app, '_products_page_offset', 0) < len(getattr(app, '_products_list_source', [])):
                self.loading_lock = True
                app.load_more_products()

# ===================== 5. APPLICATION PRINCIPALE ==============================


class ScaleApp(MDApp):
    is_connected = BooleanProperty(False)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.selected_product = None
        self.all_products = []
        self.current_weight_str = ''

        self.wifi_ip = '192.168.1.100'
        self.ethernet_ip = ''
        self.active_server_ip = '192.168.1.100'
        self.active_base_url = ''
        self.sticker_size = DEFAULT_STICKER_SIZE
        self.last_ping = 0
        self.is_offline_mode = False

        self.data_dir = ''
        self.image_cache_dir = ''
        self.store = None
        self.license_store = None
        self.cache_store = None

        self._working_ping_url = None
        self._ping_generation = 0
        self._heartbeat_in_flight = False
        self._heartbeat_started_at = 0.0
        self._heartbeat_session = None
        self._heartbeat_session_gen = -1
        self._local_probe_counter = 0
        self._heartbeat_event = None
        self._auto_refresh_event = None
        self._notify_event = None
        self._search_event = None

        self._is_logging_in = False
        self._is_fetching_products = False
        self._fetch_seq = 0
        self._is_printing = False

        self._image_lock = threading.Lock()
        self._cached_files_set = set()
        self._downloading_images = set()
        self._img_pool = ThreadPoolExecutor(max_workers=3)
        self._thread_local = threading.local()

        self.dialog = None
        self.settings_dialog = None
        self.sticker_dialog = None
        self.network_dialog = None
        self.activation_dialog_ref = None
        self.exit_dialog = None
        self._activation_trial_expired = False

        self.status_bar_bg = None
        self.status_bar_icon = None
        self.status_bar_label = None

    def _get_session(self) -> requests.Session:
        sess = getattr(self._thread_local, 'session', None)
        if sess is None:
            sess = requests.Session()
            adapter = HTTPAdapter(pool_connections=4, pool_maxsize=4)
            sess.mount('http://', adapter)
            sess.mount('https://', adapter)
            self._thread_local.session = sess
        return sess

    def _fit_dialog(self, dlg, top_pad: float = 16, side_pad: float = 14, bottom_pad: float = 12, spacer_top: float = 8):
        if not dlg:
            return
        try:
            if 'container' in dlg.ids:
                dlg.ids.container.padding = [dp(side_pad), dp(top_pad), dp(side_pad), dp(bottom_pad)]
            if 'spacer_top_box' in dlg.ids:
                dlg.ids.spacer_top_box.padding = [0, dp(spacer_top), 0, 0]
        except Exception:
            pass

    def _bind_card_focus(self, card, field, excluded_widgets=()):
        def _on_down(inst, touch):
            if not inst.collide_point(*touch.pos):
                return False
            for ex in excluded_widgets:
                if ex is not None and ex.collide_point(*touch.pos):
                    return False
            if not getattr(field, 'disabled', False) and not field.collide_point(*touch.pos):
                Clock.schedule_once(lambda _dt: setattr(field, 'focus', True), 0)
            return False

        card.bind(on_touch_down=_on_down)

    def _preserve_rv_scroll_on_append(self, rv, new_data: list, reset: bool):
        if not rv:
            return
        rv._scroll_gen = getattr(rv, '_scroll_gen', 0) + 1
        gen = rv._scroll_gen
        lm = getattr(rv, 'layout_manager', None)

        prev_h_cb = getattr(rv, '_pending_h_cb', None)
        if prev_h_cb and lm:
            try:
                lm.unbind(height=prev_h_cb)
            except Exception:
                pass
            rv._pending_h_cb = None

        def _calc_h(n: int) -> float:
            if not lm:
                return float(n * dp(96))
            item_h = float(lm.default_size[1] or dp(96))
            sp = float(lm.spacing or 0)
            pad = lm.padding or [0, 0, 0, 0]
            pad_y = float(pad[1]) + float(pad[3]) if len(pad) >= 4 else 0.0
            if n <= 0:
                return pad_y
            return pad_y + n * item_h + max(0, n - 1) * sp

        if reset:
            rv._restoring_scroll = True
            rv.data = new_data
            rv.refresh_from_data()
            rv.scroll_y = 1.0

            def _compute_scrollable_h() -> float:
                if lm is None or rv.height <= 0:
                    return 0.0
                c_h = max(float(getattr(lm, 'height', 0) or 0), float(getattr(lm, 'minimum_height', 0) or 0))
                if c_h <= 0 and new_data:
                    c_h = _calc_h(len(new_data))
                return max(0.0, c_h - float(rv.height))

            def _apply_top(*_):
                if getattr(rv, '_scroll_gen', 0) != gen:
                    return
                scrollable_h = _compute_scrollable_h()
                eff = getattr(rv, 'effect_y', None)
                if eff is not None:
                    eff.velocity = 0.0
                    if hasattr(eff, 'overscroll'):
                        eff.overscroll = 0.0
                    eff.min = -scrollable_h
                    eff.max = 0.0
                    eff.value = -scrollable_h
                rv.scroll_y = 1.0
                if hasattr(rv, 'refresh_from_viewport'):
                    rv.refresh_from_viewport()

            def _release_top(*_):
                if getattr(rv, '_scroll_gen', 0) != gen:
                    return
                _apply_top()
                rv._restoring_scroll = False
                rv.loading_lock = False

            Clock.schedule_once(_apply_top, 0)
            Clock.schedule_once(_release_top, 0.06)
            return

        if not new_data:
            rv.loading_lock = False
            return

        old_count = len(rv.data)
        old_sy = max(0.0, min(1.0, float(rv.scroll_y)))
        vp_h = max(1.0, float(rv.height))
        old_h = float(lm.height) if (lm and getattr(lm, 'height', 0) > 0) else _calc_h(old_count)
        dist_from_top = (1.0 - old_sy) * max(0.0, old_h - vp_h)

        rv._restoring_scroll = True

        def _apply_exact_scroll(*_):
            if getattr(rv, '_scroll_gen', 0) != gen:
                return
            cur_vp_h = max(1.0, float(rv.height))
            cur_lm = getattr(rv, 'layout_manager', None)
            lm_h = float(getattr(cur_lm, 'height', 0) or 0) if cur_lm else 0.0
            actual_h = lm_h if lm_h > old_h else est_new_h
            eff = getattr(rv, 'effect_y', None)
            if actual_h <= cur_vp_h:
                target_sy = 1.0
                if eff is not None:
                    eff.min = 0.0
                    eff.max = 0.0
                    eff.value = 0.0
                    eff.velocity = 0.0
                    if hasattr(eff, 'overscroll'):
                        eff.overscroll = 0.0
            else:
                scrollable_h = max(1.0, actual_h - cur_vp_h)
                clamped_dist = max(0.0, min(scrollable_h, dist_from_top))
                target_sy = max(0.0, min(1.0, 1.0 - (clamped_dist / scrollable_h)))
                target_eff = -target_sy * scrollable_h
                if eff is not None:
                    if hasattr(eff, 'overscroll'):
                        eff.overscroll = 0.0
                    if old_sy <= 0.01:
                        eff.velocity = 0.0
                    eff.min = -scrollable_h
                    eff.max = 0.0
                    eff.value = target_eff
            if lm_h >= actual_h - 1.0 or actual_h <= cur_vp_h:
                rv.scroll_y = target_sy

        def _on_lm_height(inst, val):
            if getattr(rv, '_scroll_gen', 0) != gen:
                try:
                    inst.unbind(height=_on_lm_height)
                except Exception:
                    pass
                return
            if float(val or 0) > old_h:
                _apply_exact_scroll()

        if lm is not None:
            rv._pending_h_cb = _on_lm_height
            lm.bind(height=_on_lm_height)

        rv.data.extend(new_data)
        est_new_h = _calc_h(len(rv.data))
        rv.refresh_from_data()

        def _release_scroll_lock(*_):
            if getattr(rv, '_scroll_gen', 0) != gen:
                return
            if lm is not None and getattr(rv, '_pending_h_cb', None) is _on_lm_height:
                try:
                    lm.unbind(height=_on_lm_height)
                except Exception:
                    pass
                rv._pending_h_cb = None
            _apply_exact_scroll()
            rv._restoring_scroll = False
            rv.loading_lock = False

        Clock.schedule_once(_apply_exact_scroll, 0)
        Clock.schedule_once(_release_scroll_lock, 0.04)

    def _replace_rv_data_preserve_scroll(self, rv, new_data: list):
        if not rv:
            return
        rv._scroll_gen = getattr(rv, '_scroll_gen', 0) + 1
        gen = rv._scroll_gen

        lm = getattr(rv, 'layout_manager', None)
        prev_h_cb = getattr(rv, '_pending_h_cb', None)
        if prev_h_cb and lm:
            try:
                lm.unbind(height=prev_h_cb)
            except Exception:
                pass
            rv._pending_h_cb = None

        prev_sy = max(0.0, min(1.0, float(getattr(rv, 'scroll_y', 1.0))))
        rv._restoring_scroll = True
        rv.loading_lock = True
        rv.data = new_data
        rv.refresh_from_data()

        def _apply_scroll(*_):
            if getattr(rv, '_scroll_gen', 0) != gen:
                return
            vp_h = max(1.0, float(rv.height))
            cur_lm = getattr(rv, 'layout_manager', None)
            content_h = 0.0
            if cur_lm is not None:
                content_h = max(
                    float(getattr(cur_lm, 'height', 0) or 0),
                    float(getattr(cur_lm, 'minimum_height', 0) or 0),
                )
            eff = getattr(rv, 'effect_y', None)
            if content_h <= vp_h:
                target_sy = 1.0
                if eff is not None:
                    eff.velocity = 0.0
                    if hasattr(eff, 'overscroll'):
                        eff.overscroll = 0.0
                    eff.min = 0.0
                    eff.max = 0.0
                    eff.value = 0.0
            else:
                scrollable_h = max(1.0, content_h - vp_h)
                target_sy = prev_sy
                if eff is not None:
                    eff.velocity = 0.0
                    if hasattr(eff, 'overscroll'):
                        eff.overscroll = 0.0
                    eff.min = -scrollable_h
                    eff.max = 0.0
                    eff.value = -target_sy * scrollable_h
            rv.scroll_y = target_sy
            if hasattr(rv, 'refresh_from_viewport'):
                rv.refresh_from_viewport()

        def _release_lock(*_):
            if getattr(rv, '_scroll_gen', 0) != gen:
                return
            _apply_scroll()
            rv._restoring_scroll = False
            rv.loading_lock = False

        Clock.schedule_once(_apply_scroll, 0)
        Clock.schedule_once(_release_lock, 0.05)

    def _ui_card_btn(
        self,
        text: str,
        bg_color,
        text_color=(1, 1, 1, 1),
        icon: str = None,
        height: float = 48,
        radius: float = 12,
        size_hint_x: float = 1,
        font_size: str = '14.5sp',
        border_color=None,
        elevation: int = 0,
        on_release=None,
    ) -> MDCard:
        btn = MDCard(
            orientation='horizontal',
            size_hint_x=size_hint_x,
            size_hint_y=None,
            height=dp(height),
            radius=[radius],
            elevation=elevation,
            md_bg_color=bg_color,
            ripple_behavior=True,
            spacing=dp(6),
            padding=[dp(8), 0],
        )
        if border_color is not None:
            btn.line_color = border_color
            btn.line_width = 1
        if on_release is not None:
            btn.bind(on_release=on_release)

        try:
            base_sp = float(str(font_size).lower().replace('sp', '').replace('dp', '').strip())
        except Exception:
            base_sp = 14.5

        btn.add_widget(MDBoxLayout())
        ico = None
        if icon:
            ico = MDIcon(
                icon=icon,
                theme_text_color='Custom',
                text_color=text_color,
                font_size='19sp',
                size_hint=(None, None),
                size=(dp(21), dp(21)),
                halign='center',
                valign='middle',
                pos_hint={'center_y': 0.5},
            )
            btn._ico = ico
            btn.add_widget(ico)
        lbl = MDLabel(
            text=text,
            bold=True,
            font_size=font_size,
            theme_text_color='Custom',
            text_color=text_color,
            size_hint=(None, None),
            max_lines=1,
            shorten_from='right',
            halign='center',
            valign='middle',
            pos_hint={'center_y': 0.5},
        )
        btn._lbl = lbl
        btn._last_fit_sig = None
        btn.add_widget(lbl)
        btn.add_widget(MDBoxLayout())

        def _sync_btn_fit(*_):
            if btn.width <= 0:
                return
            sig = (round(btn.width, 1), lbl.text)
            if sig == btn._last_fit_sig:
                return
            btn._last_fit_sig = sig
            pad_x = (btn.padding[0] + btn.padding[2]) if len(btn.padding) >= 4 else (btn.padding[0] * 2)
            ico_w = (ico.width + btn.spacing) if ico is not None else 0
            max_lbl_w = max(dp(10), btn.width - pad_x - ico_w)
            cur_sp = base_sp
            min_sp = max(9.5, base_sp - 4.5)
            lbl.shorten = False
            lbl.text_size = (None, None)
            lbl.font_size = f'{cur_sp}sp'
            lbl.texture_update()
            nat_w, nat_h = lbl.texture_size
            while nat_w > max_lbl_w and cur_sp > min_sp:
                cur_sp = max(min_sp, cur_sp - 0.5)
                lbl.font_size = f'{cur_sp}sp'
                lbl.texture_update()
                nat_w, nat_h = lbl.texture_size
            lbl.height = max(dp(20), nat_h)
            if nat_w > max_lbl_w:
                lbl.width = max_lbl_w
                lbl.text_size = (max_lbl_w, None)
                lbl.shorten = True
            else:
                lbl.width = nat_w
                lbl.text_size = (None, None)
                lbl.shorten = False

        btn.bind(width=_sync_btn_fit)
        lbl.bind(text=_sync_btn_fit)
        Clock.schedule_once(_sync_btn_fit, 0)
        return btn

    def _ui_icon_pill(
        self,
        icon_name: str,
        bg_color,
        icon_color,
        on_release=None,
        size_dp: float = 40,
        radius: float = 10,
        icon_size: str = '20sp',
        border_color=None,
    ):
        sz = max(dp(18), dp(size_dp) * 0.55)
        if on_release is None:
            badge = MDFloatLayout(
                size_hint=(None, None),
                size=(dp(size_dp), dp(size_dp)),
                pos_hint={'center_y': 0.5},
            )
            with badge.canvas.before:
                Color(*bg_color)
                bg_rect = RoundedRectangle(pos=badge.pos, size=badge.size, radius=[dp(radius)])
                border_line = None
                if border_color is not None:
                    Color(*border_color)
                    border_line = Line(
                        rounded_rectangle=(badge.x, badge.y, badge.width, badge.height, dp(radius)),
                        width=1,
                    )

            def _sync_badge(inst, _):
                bg_rect.pos = inst.pos
                bg_rect.size = inst.size
                if border_line is not None:
                    border_line.rounded_rectangle = (inst.x, inst.y, inst.width, inst.height, dp(radius))

            badge.bind(pos=_sync_badge, size=_sync_badge)
            ico = MDIcon(
                icon=icon_name,
                theme_text_color='Custom',
                text_color=icon_color,
                font_size=icon_size,
                size_hint=(None, None),
                size=(sz, sz),
                halign='center',
                valign='middle',
                pos_hint={'center_x': 0.5, 'center_y': 0.5},
            )
            badge._ico = ico
            badge.add_widget(ico)
            return badge

        btn = MDCard(
            size_hint=(None, None),
            size=(dp(size_dp), dp(size_dp)),
            radius=[radius],
            elevation=0,
            md_bg_color=bg_color,
            ripple_behavior=True,
            pos_hint={'center_y': 0.5},
        )
        if border_color is not None:
            btn.line_color = border_color
            btn.line_width = 1
        btn.bind(on_release=on_release)
        fl = MDFloatLayout()
        ico = MDIcon(
            icon=icon_name,
            theme_text_color='Custom',
            text_color=icon_color,
            font_size=icon_size,
            size_hint=(None, None),
            size=(sz, sz),
            halign='center',
            valign='middle',
            pos_hint={'center_x': 0.5, 'center_y': 0.5},
        )
        fl.add_widget(ico)
        btn._ico = ico
        btn.add_widget(fl)
        return btn

    def _ui_section_card(
        self,
        bg_color,
        border_color,
        icon_name: str,
        title_text: str,
        icon_color=None,
    ) -> MDCard:
        card = MDCard(
            orientation='vertical',
            radius=[14],
            padding=[dp(12), dp(10)],
            spacing=dp(8),
            elevation=0,
            adaptive_height=True,
            md_bg_color=bg_color,
            line_color=border_color,
            line_width=1,
        )
        ic_c = icon_color or (0.09, 0.44, 0.84, 1)
        hdr = MDBoxLayout(orientation='horizontal', spacing=dp(8), size_hint_y=None, height=dp(28))
        hdr.add_widget(
            MDIcon(
                icon=icon_name,
                theme_text_color='Custom',
                text_color=ic_c,
                font_size='19sp',
                size_hint=(None, None),
                size=(dp(22), dp(22)),
                pos_hint={'center_y': 0.5},
            )
        )
        hdr.add_widget(
            MDLabel(
                text=title_text,
                bold=True,
                theme_text_color='Custom',
                text_color=ic_c,
                font_style='Subtitle2',
                pos_hint={'center_y': 0.5},
            )
        )
        card.add_widget(hdr)
        card.add_widget(MDSeparator(height=dp(1), color=(0, 0, 0, 0.08)))
        return card

    def _ui_wrap_label(
        self,
        text: str,
        font_style: str = 'Body2',
        halign: str = 'left',
        bold: bool = False,
        theme_color: str = 'Secondary',
        text_color=None,
        min_h: float = 20,
        font_name: str = 'ArabicFont',
    ) -> MDLabel:
        kw = {
            'text': text,
            'font_style': font_style,
            'halign': halign,
            'bold': bold,
            'theme_text_color': theme_color,
            'size_hint_x': 1,
            'size_hint_y': None,
            'height': dp(min_h),
            'font_name': font_name,
        }
        if text_color is not None:
            kw['text_color'] = text_color
        lbl = MDLabel(**kw)
        lbl.bind(
            width=lambda inst, val: setattr(inst, 'text_size', (max(1, val), None)),
            texture_size=lambda inst, val: setattr(inst, 'height', max(dp(min_h), val[1])),
        )
        return lbl

    def _ui_info_dialog(
        self,
        title: str,
        message: str,
        button_text: str = 'COMPRIS',
        icon: str = 'alert-circle-outline',
        accent_color=(0.82, 0.12, 0.12, 1),
        soft_bg=(1, 0.94, 0.94, 1),
        border_color=(0.94, 0.78, 0.78, 1),
        auto_close_sec: float = 0,
    ):
        if self.dialog is not None:
            try:
                self.dialog.dismiss()
            except Exception:
                pass
            self.dialog = None

        content = MDBoxLayout(
            orientation='vertical',
            size_hint_y=None,
            adaptive_height=True,
            spacing=dp(12),
            padding=[0, 0, 0, dp(2)],
        )
        badge = self._ui_icon_pill(icon, soft_bg, accent_color, size_dp=56, radius=28, icon_size='28sp')
        badge.pos_hint = {'center_x': 0.5}
        content.add_widget(badge)

        content.add_widget(
            MDLabel(
                text=title,
                halign='center',
                font_style='H6',
                bold=True,
                theme_text_color='Custom',
                text_color=accent_color,
                size_hint_y=None,
                height=dp(28),
            )
        )

        msg_card = MDCard(
            orientation='vertical',
            size_hint=(1, None),
            adaptive_height=True,
            radius=[12],
            elevation=0,
            md_bg_color=soft_bg,
            line_color=border_color,
            line_width=1,
            padding=[dp(14), dp(12)],
        )
        msg_card.add_widget(
            self._ui_wrap_label(
                message,
                font_style='Body2',
                halign='center',
                bold=True,
                theme_color='Custom',
                text_color=(0.22, 0.14, 0.14, 1),
                min_h=22,
            )
        )
        content.add_widget(msg_card)

        dlg_ref = {'dlg': None, 'ev': None}

        def _close(*_):
            if dlg_ref['ev'] is not None:
                dlg_ref['ev'].cancel()
                dlg_ref['ev'] = None
            target = dlg_ref['dlg']
            if target is not None:
                dlg_ref['dlg'] = None
                try:
                    target.dismiss()
                except Exception:
                    pass
                if self.dialog is target:
                    self.dialog = None

        content.add_widget(
            self._ui_card_btn(
                button_text,
                accent_color,
                icon='check-circle-outline',
                font_size='15sp',
                elevation=1,
                on_release=_close,
            )
        )

        dlg = MDDialog(
            title='',
            type='custom',
            content_cls=content,
            size_hint=(0.90, None),
            radius=[20, 20, 20, 20],
            buttons=[],
        )
        dlg_ref['dlg'] = dlg
        dlg.bind(on_dismiss=lambda *_: _close())
        self.dialog = dlg
        dlg.open()

        if auto_close_sec and auto_close_sec > 0:
            dlg_ref['ev'] = Clock.schedule_once(_close, auto_close_sec)
        return dlg

    def _ui_confirm_dialog(
        self,
        title: str,
        message: str,
        confirm_text: str = 'CONFIRMER',
        cancel_text: str = 'ANNULER',
        icon: str = 'alert-circle-outline',
        confirm_icon: str = 'check-circle-outline',
        accent_color=(0.82, 0.12, 0.12, 1),
        soft_bg=(0.96, 0.97, 0.99, 1),
        border_color=(0.88, 0.90, 0.94, 1),
        on_confirm=None,
    ):
        content = MDBoxLayout(
            orientation='vertical',
            size_hint_y=None,
            adaptive_height=True,
            spacing=dp(12),
            padding=[0, 0, 0, dp(2)],
        )
        badge = self._ui_icon_pill(icon, soft_bg, accent_color, size_dp=56, radius=28, icon_size='28sp')
        badge.pos_hint = {'center_x': 0.5}
        content.add_widget(badge)

        content.add_widget(
            MDLabel(
                text=title,
                halign='center',
                font_style='H6',
                bold=True,
                theme_text_color='Custom',
                text_color=accent_color,
                size_hint_y=None,
                height=dp(28),
            )
        )

        msg_card = MDCard(
            orientation='vertical',
            size_hint=(1, None),
            adaptive_height=True,
            radius=[12],
            elevation=0,
            md_bg_color=soft_bg,
            line_color=border_color,
            line_width=1,
            padding=[dp(14), dp(10)],
        )
        msg_card.add_widget(
            self._ui_wrap_label(
                message,
                font_style='Body2',
                halign='center',
                bold=True,
                theme_color='Custom',
                text_color=(0.22, 0.16, 0.16, 1),
                min_h=22,
            )
        )
        content.add_widget(msg_card)

        dlg_ref = {'dlg': None}

        def _confirm_cb(*_):
            if dlg_ref['dlg']:
                dlg_ref['dlg'].dismiss()
            if on_confirm:
                on_confirm()

        btns = MDBoxLayout(orientation='horizontal', spacing=dp(10), size_hint=(1, None), height=dp(48))
        btns.add_widget(
            self._ui_card_btn(
                cancel_text,
                (0.92, 0.93, 0.95, 1),
                text_color=(0.35, 0.35, 0.4, 1),
                size_hint_x=0.42,
                on_release=lambda *_: dlg_ref['dlg'].dismiss() if dlg_ref['dlg'] else None,
            )
        )
        btns.add_widget(
            self._ui_card_btn(
                confirm_text,
                accent_color,
                text_color=(1, 1, 1, 1),
                icon=confirm_icon,
                size_hint_x=0.58,
                elevation=1,
                on_release=_confirm_cb,
            )
        )
        content.add_widget(btns)

        dlg = MDDialog(
            title='',
            type='custom',
            content_cls=content,
            size_hint=(0.90, None),
            radius=[20, 20, 20, 20],
            buttons=[],
        )
        dlg_ref['dlg'] = dlg
        dlg.open()
        return dlg

    def deep_clean_old_caches(self):
        try:
            now = time.time()
            threshold = now - CACHE_TTL_SECONDS
            cache_file = os.path.join(self.data_dir, 'products_cache.json')
            if os.path.exists(cache_file) and os.path.getmtime(cache_file) < threshold:
                try:
                    os.remove(cache_file)
                except Exception:
                    pass
            if self.image_cache_dir and os.path.exists(self.image_cache_dir):
                for fname in os.listdir(self.image_cache_dir):
                    fpath = os.path.join(self.image_cache_dir, fname)
                    if os.path.isfile(fpath) and (
                        fname.endswith('.tmp') or os.path.getmtime(fpath) < threshold or os.path.getsize(fpath) <= 64
                    ):
                        try:
                            os.remove(fpath)
                        except Exception:
                            pass
        except Exception:
            pass

    def _init_image_cache_index(self):
        with self._image_lock:
            self._cached_files_set.clear()
            if self.image_cache_dir and os.path.exists(self.image_cache_dir):
                try:
                    for fname in os.listdir(self.image_cache_dir):
                        if fname.endswith('.tmp'):
                            continue
                        fpath = os.path.join(self.image_cache_dir, fname)
                        if os.path.isfile(fpath) and os.path.getsize(fpath) > 64:
                            self._cached_files_set.add(fname)
                except Exception:
                    pass

    def build(self):
        Builder.load_string(KV_TEMPLATE)
        self.title = APP_NAME
        self.theme_cls.primary_palette = 'Blue'
        self.theme_cls.accent_palette = 'Amber'
        self.theme_cls.theme_style = 'Light'
        for style_key, spec in (
            ('H4', ['ArabicFont', 34, False, 0.25]),
            ('H5', ['ArabicFont', 24, False, 0]),
            ('H6', ['ArabicFont', 20, False, 0.15]),
            ('Subtitle1', ['ArabicFont', 16, False, 0.15]),
            ('Subtitle2', ['ArabicFont', 14, False, 0.1]),
            ('Body1', ['ArabicFont', 16, False, 0.5]),
            ('Body2', ['ArabicFont', 14, False, 0.25]),
            ('Button', ['ArabicFont', 14, True, 1.25]),
            ('Caption', ['ArabicFont', 12, False, 0.4]),
        ):
            self.theme_cls.font_styles[style_key] = spec

        try:
            self.data_dir = self.user_data_dir
            os.makedirs(self.data_dir, exist_ok=True)
            global CRASH_LOG_FILE
            CRASH_LOG_FILE = os.path.join(self.data_dir, os.path.basename(CRASH_LOG_FILE))
            self.image_cache_dir = os.path.join(self.data_dir, 'img_cache')
            os.makedirs(self.image_cache_dir, exist_ok=True)
        except Exception as e:
            log_crash(f'FS Error: {e}', 'ERROR')

        self.deep_clean_old_caches()
        self._init_image_cache_index()
        self.load_settings()

        self.root_box = MDBoxLayout(orientation='vertical')
        self.sm = MDScreenManager()
        self.sm.add_widget(self._build_login_screen())
        self.sm.add_widget(self._build_scale_screen())
        self.root_box.add_widget(self.sm)

        self.status_bar_bg = MDCard(
            orientation='horizontal',
            size_hint_y=None,
            height=dp(40),
            radius=[0],
            md_bg_color=(0.14, 0.16, 0.20, 1),
            line_color=(0.24, 0.27, 0.33, 1),
            line_width=1,
            elevation=0,
            padding=[dp(14), 0],
            spacing=dp(8),
        )
        self.status_bar_bg.add_widget(MDBoxLayout())
        self.status_bar_icon = MDIcon(
            icon='wifi-sync',
            theme_text_color='Custom',
            text_color=(0.75, 0.85, 0.98, 1),
            font_size='17sp',
            size_hint=(None, None),
            size=(dp(18), dp(18)),
            pos_hint={'center_y': 0.5},
        )
        self.status_bar_label = MDLabel(
            text='Initialisation...',
            halign='center',
            valign='middle',
            theme_text_color='Custom',
            text_color=(1, 1, 1, 1),
            font_style='Caption',
            bold=True,
            adaptive_width=True,
            pos_hint={'center_y': 0.5},
        )
        self.status_bar_bg.add_widget(self.status_bar_icon)
        self.status_bar_bg.add_widget(self.status_bar_label)
        self.status_bar_bg.add_widget(MDBoxLayout())
        self.root_box.add_widget(self.status_bar_bg)

        self.check_server_heartbeat(0)
        self._heartbeat_event = Clock.schedule_interval(self.check_server_heartbeat, 5)
        self._auto_refresh_event = Clock.schedule_interval(self._auto_refresh_products, 30)
        return self.root_box

    def _build_login_screen(self):
        screen = MDScreen(name='login')
        screen.md_bg_color = (0.97, 0.95, 0.93, 1)
        layout = MDFloatLayout()

        primary_brown = (0.36, 0.22, 0.14, 1)
        accent_gold = (0.92, 0.72, 0.42, 0.95)
        soft_border = (0.86, 0.79, 0.72, 1)

        top_banner = MDCard(
            size_hint=(1, 0.42),
            pos_hint={'top': 1},
            radius=[0, 0, 34, 34],
            elevation=0,
            md_bg_color=primary_brown,
        )
        layout.add_widget(top_banner)

        top_left = MDBoxLayout(
            orientation='horizontal',
            adaptive_size=True,
            spacing=dp(10),
            pos_hint={'top': 0.975, 'x': 0.04},
        )
        top_left.add_widget(
            MDIcon(
                icon='scale-balance',
                font_size='24sp',
                size_hint=(None, None),
                size=(dp(26), dp(26)),
                halign='center',
                valign='middle',
                pos_hint={'center_y': 0.5},
                theme_text_color='Custom',
                text_color=(0.96, 0.80, 0.54, 1),
            )
        )
        brand_col = MDBoxLayout(
            orientation='vertical',
            adaptive_size=True,
            spacing=dp(4),
            pos_hint={'center_y': 0.5},
        )
        brand_col.add_widget(
            MDLabel(
                text='PESAGE & ÉTIQUETAGE',
                bold=True,
                font_size='11.5sp',
                theme_text_color='Custom',
                text_color=(1, 0.97, 0.92, 0.96),
                adaptive_size=True,
            )
        )
        brand_col.add_widget(
            MDCard(
                size_hint=(1, None),
                height=dp(2.5),
                radius=[dp(1.5)],
                elevation=0,
                md_bg_color=accent_gold,
            )
        )
        top_left.add_widget(brand_col)
        layout.add_widget(top_left)

        top_right = MDBoxLayout(
            orientation='horizontal',
            adaptive_size=True,
            spacing=dp(8),
            pos_hint={'top': 0.98, 'right': 0.97},
        )
        status_pill = MDCard(
            size_hint=(None, None),
            size=(dp(36), dp(36)),
            radius=[18],
            elevation=0,
            md_bg_color=(1, 1, 1, 0.16),
            line_color=(1, 0.90, 0.74, 0.30),
            line_width=1,
            pos_hint={'center_y': 0.5},
        )
        s_fl = MDFloatLayout()
        self.login_status_icon = MDIcon(
            icon='circle',
            font_size='20sp',
            size_hint=(None, None),
            size=(dp(22), dp(22)),
            halign='center',
            valign='middle',
            pos_hint={'center_x': 0.5, 'center_y': 0.5},
            theme_text_color='Custom',
            text_color=(0.95, 0.65, 0.1, 1),
        )
        s_fl.add_widget(self.login_status_icon)
        status_pill.add_widget(s_fl)
        top_right.add_widget(status_pill)
        top_right.add_widget(
            self._ui_icon_pill(
                'cog-outline',
                (1, 1, 1, 0.18),
                (1, 0.97, 0.92, 1),
                on_release=lambda *_: self.open_settings_dialog(),
                size_dp=38,
                radius=19,
                icon_size='21sp',
                border_color=(1, 0.90, 0.74, 0.32),
            )
        )
        layout.add_widget(top_right)

        card_login = MDCard(
            orientation='vertical',
            size_hint=(0.88, None),
            adaptive_height=True,
            pos_hint={'center_x': 0.5, 'center_y': 0.51},
            padding=[dp(24), dp(24), dp(24), dp(24)],
            spacing=dp(12),
            radius=[24, 24, 24, 24],
            elevation=4,
            md_bg_color=(1, 1, 1, 1),
            line_color=soft_border,
            line_width=1.2,
        )

        icon_badge = self._ui_icon_pill(
            'scale-balance',
            (0.96, 0.92, 0.87, 1),
            primary_brown,
            size_dp=72,
            radius=36,
            icon_size='38sp',
            border_color=(0.85, 0.74, 0.62, 1),
        )
        icon_badge.pos_hint = {'center_x': 0.5}
        card_login.add_widget(icon_badge)

        title_box = MDBoxLayout(orientation='vertical', size_hint_y=None, adaptive_height=True, spacing=dp(2))
        title_box.add_widget(
            MDLabel(
                text=APP_NAME,
                halign='center',
                font_style='H5',
                bold=True,
                adaptive_height=True,
                theme_text_color='Custom',
                text_color=(0.20, 0.12, 0.08, 1),
            )
        )
        title_box.add_widget(
            MDLabel(
                text='Espace Balance & Étiquetage',
                halign='center',
                font_style='Caption',
                bold=True,
                theme_text_color='Custom',
                text_color=(0.52, 0.38, 0.29, 1),
                adaptive_height=True,
            )
        )
        card_login.add_widget(title_box)

        user_card = MDCard(
            orientation='horizontal',
            size_hint=(1, None),
            height=dp(64),
            radius=[12],
            elevation=0,
            md_bg_color=(0.99, 0.98, 0.96, 1),
            line_color=soft_border,
            line_width=1.1,
            padding=[dp(14), dp(8), dp(12), dp(4)],
            spacing=dp(8),
        )
        user_card.add_widget(
            MDIcon(
                icon='account-outline',
                theme_text_color='Custom',
                text_color=primary_brown,
                font_size='22sp',
                size_hint_x=None,
                width=dp(24),
                pos_hint={'center_y': 0.5},
            )
        )
        self.user_field = SmartTextField(
            hint_text='Utilisateur',
            text='ADMIN',
            mode='line',
            active_line=True,
            line_color_normal=(0.70, 0.58, 0.48, 0.75),
            line_color_focus=primary_brown,
            text_color_normal=(0.18, 0.11, 0.07, 1),
            text_color_focus=(0.12, 0.07, 0.04, 1),
            hint_text_color_normal=(0.55, 0.44, 0.36, 1),
            hint_text_color_focus=primary_brown,
            pos_hint={'center_y': 0.5},
        )
        user_card.add_widget(self.user_field)
        self._bind_card_focus(user_card, self.user_field)
        card_login.add_widget(user_card)

        pass_card = MDCard(
            orientation='horizontal',
            size_hint=(1, None),
            height=dp(64),
            radius=[12],
            elevation=0,
            md_bg_color=(0.99, 0.98, 0.96, 1),
            line_color=soft_border,
            line_width=1.1,
            padding=[dp(14), dp(8), dp(4), dp(4)],
            spacing=dp(8),
        )
        pass_card.add_widget(
            MDIcon(
                icon='lock-outline',
                theme_text_color='Custom',
                text_color=primary_brown,
                font_size='22sp',
                size_hint_x=None,
                width=dp(24),
                pos_hint={'center_y': 0.5},
            )
        )
        self.pass_field = SmartTextField(
            hint_text='Mot de passe',
            password=True,
            mode='line',
            active_line=True,
            line_color_normal=(0.70, 0.58, 0.48, 0.75),
            line_color_focus=primary_brown,
            text_color_normal=(0.18, 0.11, 0.07, 1),
            text_color_focus=(0.12, 0.07, 0.04, 1),
            hint_text_color_normal=(0.55, 0.44, 0.36, 1),
            hint_text_color_focus=primary_brown,
            pos_hint={'center_y': 0.5},
        )
        self.pass_field.bind(on_text_validate=lambda *_: self.do_login(self.user_field.get_value(), self.pass_field.get_value()))
        btn_eye = MDIconButton(
            icon='eye-off-outline',
            theme_text_color='Custom',
            text_color=(0.52, 0.40, 0.32, 1),
            icon_size='20sp',
            pos_hint={'center_y': 0.5},
            on_release=lambda b: [
                setattr(self.pass_field, 'password', not self.pass_field.password),
                setattr(b, 'icon', 'eye-off-outline' if self.pass_field.password else 'eye-outline'),
            ],
        )
        pass_card.add_widget(self.pass_field)
        pass_card.add_widget(btn_eye)
        self._bind_card_focus(pass_card, self.pass_field, (btn_eye,))
        card_login.add_widget(pass_card)

        card_login.add_widget(
            self._ui_card_btn(
                'SE CONNECTER',
                primary_brown,
                icon='login',
                height=50,
                font_size='15.5sp',
                elevation=2,
                on_release=lambda *_: self.do_login(self.user_field.get_value(), self.pass_field.get_value()),
            )
        )
        layout.add_widget(card_login)

        layout.add_widget(
            MDLabel(
                text=f'{APP_NAME} v{APP_VERSION} © {APP_YEAR}',
                halign='center',
                pos_hint={'center_x': 0.5, 'y': 0.03},
                size_hint_y=None,
                height=dp(20),
                font_style='Caption',
                bold=True,
                theme_text_color='Custom',
                text_color=(0.48, 0.36, 0.28, 1),
            )
        )
        screen.add_widget(layout)
        return screen

    def _build_scale_screen(self):
        screen = MDScreen(name='scale')
        self.bottom_nav = MDBottomNavigation()

        primary_brown = (0.36, 0.22, 0.14, 1)
        soft_border = (0.86, 0.79, 0.72, 1)
        warm_bg = (0.97, 0.95, 0.93, 1)

        tab_products = MDBottomNavigationItem(
            name='screen_products',
            text='Produits',
            icon='package-variant',
        )
        prod_root = MDBoxLayout(orientation='vertical', md_bg_color=warm_bg)

        header_wrap = MDBoxLayout(orientation='vertical', adaptive_height=True, md_bg_color=(1, 1, 1, 1))

        prod_toolbar = MDCard(
            orientation='horizontal',
            size_hint=(1, None),
            height=dp(64),
            radius=[0, 0, 20, 20],
            elevation=3,
            md_bg_color=primary_brown,
            padding=[dp(12), dp(8)],
            spacing=dp(10),
        )
        prod_toolbar.add_widget(
            self._ui_icon_pill(
                'logout',
                (0.86, 0.16, 0.18, 1),
                (1, 1, 1, 1),
                on_release=lambda *_: self.logout(),
                size_dp=40,
                radius=20,
                icon_size='20sp',
                border_color=(1, 1, 1, 0.30),
            )
        )
        title_col = MDBoxLayout(orientation='vertical', size_hint_x=1, adaptive_height=True, spacing=dp(2), pos_hint={'center_y': 0.5})
        title_col.add_widget(
            MDLabel(
                text=APP_NAME,
                bold=True,
                font_size='18sp',
                theme_text_color='Custom',
                text_color=(1, 0.97, 0.92, 1),
                halign='left',
                shorten=True,
                size_hint_y=None,
                height=dp(24),
            )
        )
        self.lbl_prod_subtitle = MDLabel(
            text='Produits pesables (KG)',
            bold=True,
            font_size='12sp',
            theme_text_color='Custom',
            text_color=(0.96, 0.84, 0.66, 0.95),
            halign='left',
            shorten=True,
            size_hint_y=None,
            height=dp(16),
        )
        title_col.add_widget(self.lbl_prod_subtitle)
        prod_toolbar.add_widget(title_col)

        prod_toolbar.add_widget(
            self._ui_icon_pill(
                'printer-settings',
                (1, 1, 1, 0.18),
                (1, 0.97, 0.92, 1),
                on_release=lambda *_: self.open_sticker_settings_dialog(),
                size_dp=40,
                radius=20,
                icon_size='21sp',
                border_color=(1, 0.90, 0.74, 0.30),
            )
        )
        header_wrap.add_widget(prod_toolbar)

        search_row = MDBoxLayout(
            orientation='horizontal',
            padding=[dp(12), dp(10), dp(12), dp(10)],
            spacing=dp(8),
            size_hint_y=None,
            height=dp(66),
            md_bg_color=(1, 1, 1, 1),
        )
        search_card = MDCard(
            orientation='horizontal',
            size_hint_x=1,
            size_hint_y=None,
            height=dp(46),
            radius=[12],
            elevation=0,
            md_bg_color=(0.99, 0.98, 0.96, 1),
            line_color=soft_border,
            line_width=1,
            padding=[dp(12), 0, dp(4), 0],
            spacing=dp(6),
            pos_hint={'center_y': 0.5},
        )
        search_card.add_widget(
            MDIcon(
                icon='magnify',
                theme_text_color='Custom',
                text_color=primary_brown,
                font_size='20sp',
                size_hint_x=None,
                width=dp(22),
                pos_hint={'center_y': 0.5},
            )
        )
        self.search_box = SmartTextField(
            hint_text='Rechercher un produit...',
            mode='line',
            active_line=False,
            line_color_normal=(0, 0, 0, 0),
            line_color_focus=(0, 0, 0, 0),
            text_color_normal=(0.18, 0.11, 0.07, 1),
            text_color_focus=(0.12, 0.07, 0.04, 1),
            hint_text_color_normal=(0.55, 0.44, 0.36, 1),
            hint_text_color_focus=primary_brown,
            pos_hint={'center_y': 0.5},
        )
        self.search_box.bind(text=self._on_search_text)
        search_card.add_widget(self.search_box)
        self.btn_clear_search = MDIconButton(
            icon='close-circle-outline',
            theme_text_color='Hint',
            icon_size='19sp',
            pos_hint={'center_y': 0.5},
            opacity=0,
            disabled=True,
            on_release=lambda *_: self.search_box.set_raw_value(''),
        )
        search_card.add_widget(self.btn_clear_search)
        self._bind_card_focus(search_card, self.search_box, (self.btn_clear_search,))
        search_row.add_widget(search_card)
        header_wrap.add_widget(search_row)
        header_wrap.add_widget(MDSeparator(height=dp(1), color=(0.90, 0.85, 0.80, 1)))
        prod_root.add_widget(header_wrap)

        self.rv_products = ProductRecycleView()
        self.rv_products.size_hint_y = 1
        prod_root.add_widget(self.rv_products)

        tab_products.add_widget(prod_root)
        self.bottom_nav.add_widget(tab_products)

        tab_weigh = MDBottomNavigationItem(
            name='screen_weigh',
            text='Balance',
            icon='scale',
        )
        weigh_root = MDBoxLayout(orientation='vertical', md_bg_color=warm_bg)

        weigh_toolbar = MDCard(
            orientation='horizontal',
            size_hint=(1, None),
            height=dp(64),
            radius=[0, 0, 20, 20],
            elevation=3,
            md_bg_color=primary_brown,
            padding=[dp(12), dp(8)],
            spacing=dp(10),
        )
        weigh_toolbar.add_widget(
            self._ui_icon_pill(
                'arrow-left',
                (1, 1, 1, 0.18),
                (1, 0.97, 0.92, 1),
                on_release=lambda *_: self.bottom_nav.switch_tab('screen_products'),
                size_dp=40,
                radius=20,
                icon_size='21sp',
                border_color=(1, 0.90, 0.74, 0.30),
            )
        )
        w_title_col = MDBoxLayout(orientation='vertical', size_hint_x=1, adaptive_height=True, spacing=dp(2), pos_hint={'center_y': 0.5})
        w_title_col.add_widget(
            MDLabel(
                text='Balance',
                bold=True,
                font_size='18sp',
                theme_text_color='Custom',
                text_color=(1, 0.97, 0.92, 1),
                halign='left',
                shorten=True,
                size_hint_y=None,
                height=dp(24),
            )
        )
        self.lbl_sticker_subtitle = MDLabel(
            text=f'Étiquette : {self.sticker_size} mm',
            bold=True,
            font_size='12sp',
            theme_text_color='Custom',
            text_color=(0.96, 0.84, 0.66, 0.95),
            halign='left',
            shorten=True,
            size_hint_y=None,
            height=dp(16),
        )
        w_title_col.add_widget(self.lbl_sticker_subtitle)
        weigh_toolbar.add_widget(w_title_col)
        weigh_toolbar.add_widget(
            self._ui_icon_pill(
                'printer-settings',
                (1, 1, 1, 0.18),
                (1, 0.97, 0.92, 1),
                on_release=lambda *_: self.open_sticker_settings_dialog(),
                size_dp=40,
                radius=20,
                icon_size='21sp',
                border_color=(1, 0.90, 0.74, 0.30),
            )
        )
        weigh_root.add_widget(weigh_toolbar)

        weigh_body = MDBoxLayout(
            orientation='vertical',
            spacing=dp(10),
            padding=[dp(14), dp(12), dp(14), dp(12)],
        )

        sel_card = MDCard(
            orientation='vertical',
            size_hint=(1, None),
            adaptive_height=True,
            padding=[dp(14), dp(10)],
            spacing=dp(8),
            radius=[14],
            elevation=0,
            md_bg_color=(1, 1, 1, 1),
            line_color=soft_border,
            line_width=1,
        )
        sel_hdr = MDBoxLayout(orientation='horizontal', size_hint_y=None, height=dp(26), spacing=dp(8))
        sel_hdr.add_widget(self._ui_icon_pill('scale', (0.96, 0.92, 0.87, 1), primary_brown, size_dp=26, radius=8, icon_size='16sp'))
        sel_hdr.add_widget(MDLabel(text='PRODUIT SÉLECTIONNÉ', font_style='Caption', bold=True, theme_text_color='Custom', text_color=primary_brown, valign='middle', size_hint_x=0.52))
        self.lbl_price_unit = MDLabel(
            text='0.00 DA / kg',
            halign='right',
            valign='middle',
            bold=True,
            font_style='Subtitle2',
            theme_text_color='Custom',
            text_color=(0.04, 0.58, 0.22, 1),
            size_hint_x=0.48,
        )
        sel_hdr.add_widget(self.lbl_price_unit)
        sel_card.add_widget(sel_hdr)
        sel_card.add_widget(MDSeparator(height=dp(1), color=(0.90, 0.86, 0.82, 1)))
        self.lbl_name = MDLabel(
            text='---',
            halign='center',
            valign='middle',
            font_style='H6',
            bold=True,
            font_name='ArabicFont',
            theme_text_color='Custom',
            text_color=(0.18, 0.11, 0.07, 1),
            max_lines=2,
            size_hint_y=None,
            height=dp(44),
        )
        sel_card.add_widget(self.lbl_name)
        weigh_body.add_widget(sel_card)

        kpi_row = MDGridLayout(cols=2, spacing=dp(10), size_hint_y=None, height=dp(76))
        weight_card = MDCard(
            orientation='vertical',
            radius=[14],
            elevation=0,
            md_bg_color=(0.93, 0.99, 0.95, 1),
            line_color=(0.05, 0.62, 0.28, 1),
            line_width=1.4,
            padding=[dp(10), dp(6)],
            spacing=dp(2),
        )
        weight_card.add_widget(
            MDLabel(
                text='POIDS (g)',
                halign='center',
                font_style='Caption',
                bold=True,
                theme_text_color='Custom',
                text_color=(0.04, 0.52, 0.22, 1),
                size_hint_y=None,
                height=dp(16),
            )
        )
        self.lbl_weight = MDLabel(
            text='0',
            font_size='28sp',
            bold=True,
            halign='center',
            valign='middle',
            theme_text_color='Custom',
            text_color=(0.55, 0.58, 0.64, 1),
        )
        weight_card.add_widget(self.lbl_weight)

        total_card = MDCard(
            orientation='vertical',
            radius=[14],
            elevation=0,
            md_bg_color=(0.98, 0.95, 0.90, 1),
            line_color=(0.85, 0.74, 0.62, 1),
            line_width=1.1,
            padding=[dp(10), dp(6)],
            spacing=dp(2),
        )
        total_card.add_widget(
            MDLabel(
                text='TOTAL',
                halign='center',
                font_style='Caption',
                bold=True,
                theme_text_color='Custom',
                text_color=primary_brown,
                size_hint_y=None,
                height=dp(16),
            )
        )
        self.lbl_total = MDLabel(
            text='0.00 DA',
            font_size='22sp',
            bold=True,
            halign='center',
            valign='middle',
            theme_text_color='Custom',
            text_color=(0.04, 0.58, 0.22, 1),
        )
        total_card.add_widget(self.lbl_total)

        kpi_row.add_widget(weight_card)
        kpi_row.add_widget(total_card)
        weigh_body.add_widget(kpi_row)

        keypad = MDGridLayout(cols=3, spacing=dp(8), size_hint_y=1)
        for key in ('7', '8', '9', '4', '5', '6', '1', '2', '3', 'C', '0', 'DEL'):
            if key == 'DEL':
                del_card = MDCard(
                    md_bg_color=(1, 0.93, 0.93, 1),
                    line_color=(0.94, 0.78, 0.78, 1),
                    line_width=1,
                    radius=[12],
                    elevation=0,
                    ripple_behavior=True,
                    on_release=lambda *_: self.backspace(),
                )
                d_fl = MDFloatLayout()
                d_fl.add_widget(
                    MDIcon(
                        icon='backspace-outline',
                        theme_text_color='Custom',
                        text_color=(0.82, 0.14, 0.14, 1),
                        font_size='24sp',
                        size_hint=(None, None),
                        size=(dp(26), dp(26)),
                        halign='center',
                        valign='middle',
                        pos_hint={'center_x': 0.5, 'center_y': 0.5},
                    )
                )
                del_card.add_widget(d_fl)
                keypad.add_widget(del_card)
            elif key == 'C':
                clr_card = MDCard(
                    md_bg_color=(1, 0.96, 0.90, 1),
                    line_color=(0.94, 0.80, 0.62, 1),
                    line_width=1,
                    radius=[12],
                    elevation=0,
                    ripple_behavior=True,
                    on_release=lambda *_: self.clear_weight(),
                )
                clr_card.add_widget(
                    MDLabel(
                        text='C',
                        halign='center',
                        valign='middle',
                        font_size='22sp',
                        bold=True,
                        theme_text_color='Custom',
                        text_color=(0.85, 0.42, 0, 1),
                    )
                )
                keypad.add_widget(clr_card)
            else:
                key_card = MDCard(
                    md_bg_color=(1, 1, 1, 1),
                    line_color=soft_border,
                    line_width=1,
                    radius=[12],
                    elevation=0,
                    ripple_behavior=True,
                    on_release=lambda _, k=key: self.add_digit(k),
                )
                key_card.add_widget(
                    MDLabel(
                        text=key,
                        halign='center',
                        valign='middle',
                        font_size='23sp',
                        bold=True,
                        theme_text_color='Custom',
                        text_color=(0.18, 0.11, 0.07, 1),
                    )
                )
                keypad.add_widget(key_card)
        weigh_body.add_widget(keypad)

        weigh_body.add_widget(
            self._ui_card_btn(
                "IMPRIMER L'ÉTIQUETTE",
                (0.04, 0.62, 0.25, 1),
                icon='printer',
                height=52,
                radius=12,
                font_size='16sp',
                elevation=1,
                on_release=lambda *_: self.send_print_command(),
            )
        )

        weigh_root.add_widget(weigh_body)
        tab_weigh.add_widget(weigh_root)
        self.bottom_nav.add_widget(tab_weigh)

        Clock.schedule_once(self._style_bottom_nav, 0)
        screen.add_widget(self.bottom_nav)
        return screen

    def show_activation_dialog(self, trial_expired=True, days_left=0):
        self._activation_trial_expired = bool(trial_expired)
        device_id = get_device_id()

        wrapper = MDBoxLayout(
            orientation='vertical',
            size_hint_y=None,
            height=min(dp(560), Window.height * 0.84),
            padding=0,
        )
        scroll = MDScrollView(size_hint_y=1, bar_width=dp(3))
        content = MDBoxLayout(
            orientation='vertical',
            spacing=dp(11),
            size_hint_y=None,
            adaptive_height=True,
            padding=[0, dp(2), 0, dp(4)],
        )

        icon_name = 'shield-lock' if trial_expired else 'shield-check'
        icon_col = (0.82, 0.12, 0.12, 1) if trial_expired else (0.09, 0.44, 0.84, 1)
        badge_bg = (1, 0.92, 0.92, 1) if trial_expired else (0.90, 0.95, 1, 1)

        badge = self._ui_icon_pill(icon_name, badge_bg, icon_col, size_dp=66, radius=33, icon_size='34sp')
        badge.pos_hint = {'center_x': 0.5}
        content.add_widget(badge)

        if trial_expired:
            t_txt = "Période d'essai terminée"
            s_txt = "L'application est verrouillée.\nVeuillez saisir votre clé d'activation pour continuer."
            t_col = (0.80, 0.12, 0.12, 1)
        else:
            t_txt = f'Essai : {days_left} jour(s) restant(s)'
            s_txt = "Profitez de votre essai gratuit ou activez l'application dès maintenant."
            t_col = (0.09, 0.44, 0.84, 1)

        hdr_box = MDBoxLayout(orientation='vertical', spacing=dp(4), adaptive_height=True)
        hdr_box.add_widget(MDLabel(text=t_txt, halign='center', font_style='H6', bold=True, theme_text_color='Custom', text_color=t_col, adaptive_height=True))
        hdr_box.add_widget(MDLabel(text=s_txt, halign='center', font_style='Caption', theme_text_color='Secondary', adaptive_height=True))
        content.add_widget(hdr_box)

        id_card = MDCard(
            orientation='vertical',
            radius=[12],
            padding=[dp(12), dp(10)],
            md_bg_color=(0.95, 0.97, 1, 1),
            line_color=(0.82, 0.88, 0.96, 1),
            line_width=1,
            elevation=0,
            size_hint_y=None,
            adaptive_height=True,
            spacing=dp(4),
        )
        id_card.add_widget(MDLabel(text="ID de l'appareil :", halign='left', font_style='Caption', bold=True, theme_text_color='Secondary', adaptive_height=True))
        id_row = MDBoxLayout(orientation='horizontal', spacing=dp(8), size_hint_y=None, height=dp(40))
        id_row.add_widget(MDTextField(text=device_id, readonly=True, font_size='15sp', mode='line', active_line=False, line_color_normal=(0, 0, 0, 0), size_hint_x=1, pos_hint={'center_y': 0.5}))
        id_row.add_widget(
            self._ui_icon_pill(
                'content-copy',
                (0.86, 0.92, 1, 1),
                (0.09, 0.44, 0.84, 1),
                on_release=lambda *_: [Clipboard.copy(device_id), self.notify('Copié dans le presse-papiers', 'success')],
                size_dp=38,
                icon_size='19sp',
            )
        )
        id_card.add_widget(id_row)
        content.add_widget(id_card)

        key_card = MDCard(
            orientation='horizontal',
            size_hint=(1, None),
            height=dp(58),
            radius=[12],
            elevation=0,
            md_bg_color=(0.97, 0.98, 0.99, 1),
            line_color=(0.86, 0.88, 0.93, 1),
            line_width=1,
            padding=[dp(12), 0, dp(8), 0],
            spacing=dp(8),
        )
        self.field_key = NoMenuTextField(
            hint_text='Saisir la clé de licence',
            mode='line',
            line_color_normal=(0, 0, 0, 0),
            line_color_focus=(0, 0, 0, 0),
            size_hint_x=1,
            pos_hint={'center_y': 0.5},
        )
        btn_paste_key = self._ui_icon_pill(
            'content-paste',
            (0.91, 0.95, 1, 1),
            (0.09, 0.44, 0.84, 1),
            on_release=lambda *_: setattr(self.field_key, 'text', Clipboard.paste()),
            size_dp=38,
            icon_size='19sp',
        )
        key_card.add_widget(self.field_key)
        key_card.add_widget(btn_paste_key)
        self._bind_card_focus(key_card, self.field_key, (btn_paste_key,))
        content.add_widget(key_card)

        content.add_widget(
            self._ui_card_btn(
                "ACTIVER L'APPLICATION",
                (0.0, 0.62, 0.25, 1),
                icon='check-decagram',
                height=50,
                font_size='15sp',
                elevation=1,
                on_release=lambda *_: self.validate_activation(self.field_key.text, self.activation_dialog_ref),
            )
        )

        class _OnlineActCard(MDCard):
            text = StringProperty("Demander l'activation en ligne")
            icon = StringProperty('earth')

            def __init__(self, **kwargs):
                super().__init__(**kwargs)
                self.orientation = 'horizontal'
                self.size_hint = (1, None)
                self.height = dp(48)
                self.radius = [12]
                self.elevation = 0
                self.md_bg_color = (0.09, 0.44, 0.84, 1)
                self.ripple_behavior = True
                self.spacing = dp(8)
                self.padding = [dp(10), 0]

                self._ico = MDIcon(icon=self.icon, theme_text_color='Custom', text_color=(1, 1, 1, 1), font_size='20sp', size_hint_x=None, width=dp(22), pos_hint={'center_y': 0.5})
                self._lbl = MDLabel(text=self.text, bold=True, font_size='14sp', theme_text_color='Custom', text_color=(1, 1, 1, 1), adaptive_width=True, shorten=True, pos_hint={'center_y': 0.5})
                self.add_widget(MDBoxLayout())
                self.add_widget(self._ico)
                self.add_widget(self._lbl)
                self.add_widget(MDBoxLayout())
                self.bind(
                    text=lambda inst, val: setattr(self._lbl, 'text', val),
                    icon=lambda inst, val: setattr(self._ico, 'icon', val),
                    disabled=lambda inst, val: setattr(self, 'opacity', 0.65 if val else 1.0),
                )

        self.online_act_btn = _OnlineActCard(on_release=self.request_online_activation_mobile)
        content.add_widget(self.online_act_btn)

        if not trial_expired:
            content.add_widget(
                self._ui_card_btn(
                    "Continuer l'essai gratuit",
                    (0.92, 0.94, 0.97, 1),
                    text_color=(0.09, 0.44, 0.84, 1),
                    height=44,
                    font_size='13.5sp',
                    on_release=lambda *_: self.continue_trial(self.activation_dialog_ref),
                )
            )

        scroll.add_widget(content)
        wrapper.add_widget(scroll)

        self.activation_dialog_ref = MDDialog(
            title='',
            type='custom',
            content_cls=wrapper,
            size_hint=(0.94, None),
            auto_dismiss=False,
            radius=[20, 20, 20, 20],
            buttons=[],
        )
        self._fit_dialog(self.activation_dialog_ref, top_pad=14, side_pad=14, bottom_pad=14, spacer_top=0)
        self.activation_dialog_ref.open()

    def _style_bottom_nav(self, dt=0):
        nav = getattr(self, 'bottom_nav', None)
        if not nav or 'tab_bar' not in getattr(nav, 'ids', {}):
            return
        try:
            nav.panel_color = (1, 1, 1, 1)
            nav.selected_color_background = (0.96, 0.91, 0.85, 1)
            nav.text_color_active = (0.36, 0.22, 0.14, 1)
            nav.text_color_normal = (0.50, 0.43, 0.38, 1)
            nav.font_name = 'ArabicFont'
        except Exception:
            pass

    def on_start(self):
        self._patch_kivy_async_image()
        if platform == 'android':
            from android.permissions import Permission, request_permissions
            from android.runnable import run_on_ui_thread
            from jnius import autoclass

            version_cls = autoclass('android.os.Build$VERSION')
            perms = [Permission.INTERNET]
            if version_cls.SDK_INT <= 32:
                perms.extend([Permission.WRITE_EXTERNAL_STORAGE, Permission.READ_EXTERNAL_STORAGE])
            request_permissions(perms)

            @run_on_ui_thread
            def set_keep_screen_on():
                try:
                    PythonActivity = autoclass('org.kivy.android.PythonActivity')
                    PythonActivity.mActivity.getWindow().addFlags(128)
                except Exception as e:
                    log_crash(f'Screen Keep On Error: {e}', 'ERROR')

            set_keep_screen_on()

        Window.bind(on_keyboard=self.on_keyboard_handler)
        Clock.schedule_once(self._deferred_start, 0.4)

    def _patch_kivy_async_image(self):
        try:
            from kivy.uix.image import AsyncImage

            if getattr(AsyncImage, '_magpro_safe_patched', False):
                return

            orig_on_source_load = AsyncImage._on_source_load
            orig_on_source_error = AsyncImage._on_source_error
            orig_texture_update = AsyncImage.texture_update

            def _on_source_load(img_self, *largs):
                core = getattr(img_self, '_coreimage', None)
                if core is None:
                    return
                if largs and hasattr(largs[0], 'image') and largs[0] is not core:
                    try:
                        largs[0].unbind(
                            on_load=img_self._on_source_load,
                            on_error=img_self._on_source_error,
                        )
                    except Exception:
                        pass
                    return
                if getattr(core, 'image', None) is None:
                    return
                return orig_on_source_load(img_self, *largs)

            def _on_source_error(img_self, *largs):
                core = getattr(img_self, '_coreimage', None)
                if core is None:
                    return
                if largs and hasattr(largs[0], 'image') and largs[0] is not core:
                    try:
                        largs[0].unbind(
                            on_load=img_self._on_source_load,
                            on_error=img_self._on_source_error,
                        )
                    except Exception:
                        pass
                    return
                return orig_on_source_error(img_self, *largs)

            def texture_update(img_self, *largs):
                core = getattr(img_self, '_coreimage', None)
                src = getattr(img_self, 'source', '')
                if core is not None and (not src or getattr(core, 'filename', src) != src):
                    try:
                        core.unbind(
                            on_load=img_self._on_source_load,
                            on_error=img_self._on_source_error,
                        )
                    except Exception:
                        pass
                    if not src:
                        img_self._coreimage = None
                return orig_texture_update(img_self, *largs)

            AsyncImage._on_source_load = _on_source_load
            AsyncImage._on_source_error = _on_source_error
            AsyncImage.texture_update = texture_update
            AsyncImage._magpro_safe_patched = True
        except Exception as e:
            log_crash(f'AsyncImage patch error: {e}', 'ERROR')

    def _deferred_start(self, dt):
        status, days_left = self.check_license_validity()
        if status in ('EXPIRED', 'TAMPERED'):
            self.show_activation_dialog(trial_expired=True)
            return
        if status == 'TRIAL':
            self.show_activation_dialog(trial_expired=False, days_left=days_left)
            return
        self.continue_trial(None)

    def continue_trial(self, dialog_ref):
        if dialog_ref:
            try:
                dialog_ref.dismiss()
            except Exception:
                pass
            self.activation_dialog_ref = None
        self._activation_trial_expired = False

        if self.store and self.store.exists('credentials'):
            creds = self.store.get('credentials')
            user = creds.get('username', 'ADMIN')
            pwd = creds.get('password', '')
            self.user_field.set_raw_value(user)
            self.pass_field.set_raw_value(pwd)
            Clock.schedule_once(self.user_field._sync_hint_position, 0)
            Clock.schedule_once(self.pass_field._sync_hint_position, 0)
            if user:
                Clock.schedule_once(lambda _dt: self.do_login(user, pwd), 0.5)

    def on_pause(self):
        return True

    def on_resume(self):
        if platform == 'android':
            try:
                from android.runnable import run_on_ui_thread
                from jnius import autoclass

                @run_on_ui_thread
                def _keep_screen():
                    try:
                        PythonActivity = autoclass('org.kivy.android.PythonActivity')
                        PythonActivity.mActivity.getWindow().addFlags(128)
                    except Exception:
                        pass

                _keep_screen()
            except Exception:
                pass
        self.check_server_heartbeat(0)
        if getattr(self, 'sm', None) and self.sm.current == 'scale' and self.is_connected and not self._is_fetching_products:
            self.fetch_products(force_refresh=False)
        return True

    def on_stop(self):
        for ev_attr in ('_heartbeat_event', '_auto_refresh_event', '_notify_event', '_search_event'):
            ev = getattr(self, ev_attr, None)
            if ev is not None:
                try:
                    ev.cancel()
                except Exception:
                    pass
                setattr(self, ev_attr, None)
        if self._heartbeat_session is not None:
            try:
                self._heartbeat_session.close()
            except Exception:
                pass
            self._heartbeat_session = None
        sess = getattr(self._thread_local, 'session', None)
        if sess is not None:
            try:
                sess.close()
            except Exception:
                pass
        try:
            self._img_pool.shutdown(wait=False)
        except Exception:
            pass

    def _auto_refresh_products(self, dt=0):
        if self.sm.current == 'scale' and self.is_connected and not self._is_fetching_products:
            self.fetch_products(force_refresh=False)

    def on_keyboard_handler(self, window, key, *args):
        if key != 27:
            return False

        act_dlg = getattr(self, 'activation_dialog_ref', None)
        if act_dlg and act_dlg.parent:
            if self._activation_trial_expired:
                return True
            self.continue_trial(act_dlg)
            return True

        for d_name in ('sticker_dialog', 'network_dialog', 'settings_dialog', 'dialog', 'exit_dialog'):
            dlg = getattr(self, d_name, None)
            if dlg and dlg.parent:
                try:
                    dlg.dismiss()
                except Exception:
                    pass
                setattr(self, d_name, None)
                return True

        if self.sm.current == 'scale':
            tab_mgr = self.bottom_nav.ids.get('tab_manager') if getattr(self, 'bottom_nav', None) else None
            cur_tab = getattr(tab_mgr, 'current', 'screen_products') if tab_mgr else 'screen_products'
            if cur_tab != 'screen_products' or self.selected_product:
                self.selected_product = None
                self.clear_weight()
                if getattr(self, 'lbl_name', None):
                    self.lbl_name.text = '---'
                if getattr(self, 'lbl_price_unit', None):
                    self.lbl_price_unit.text = '0.00 DA / kg'
                self.bottom_nav.switch_tab('screen_products')
                return True

        self.show_exit_confirmation()
        return True

    def show_exit_confirmation(self):
        if self.exit_dialog and self.exit_dialog.parent:
            return

        def _hard_exit():
            self.stop()
            sys.exit(0)

        self.exit_dialog = self._ui_confirm_dialog(
            title='Fermeture',
            message="Voulez-vous vraiment quitter l'application ?",
            confirm_text='OUI, QUITTER',
            cancel_text='NON',
            icon='power',
            confirm_icon='power',
            on_confirm=_hard_exit,
        )

    def load_settings(self):
        try:
            self.store = load_safe_store(self.data_dir, 'scale_settings.json')
            self.license_store = load_safe_store(self.data_dir, 'scale_license.json')
            self.cache_store = load_safe_store(self.data_dir, 'products_cache.json')
            if self.store.exists('config'):
                config = self.store.get('config')
                self.wifi_ip = config.get('wifi_ip', self.wifi_ip)
                self.ethernet_ip = config.get('eth_ip', self.ethernet_ip)
                saved_size = config.get('sticker_size', self.sticker_size)
                self.sticker_size = saved_size if saved_size in VALID_STICKER_SIZES else DEFAULT_STICKER_SIZE
            self.active_server_ip = self.wifi_ip or self.ethernet_ip
            self._invalidate_ping_cache()
        except Exception as e:
            log_crash(f'Load Settings Error: {e}', 'ERROR')

    def _invalidate_ping_cache(self):
        self._working_ping_url = None
        self.active_base_url = ''
        self._ping_generation += 1

    def check_server_heartbeat(self, dt=0):
        if self._heartbeat_in_flight:
            if (time.monotonic() - self._heartbeat_started_at) < 10.0:
                return
        threading.Thread(target=self._fast_heartbeat_worker, daemon=True).start()

    def _fast_heartbeat_worker(self):
        self._heartbeat_in_flight = True
        self._heartbeat_started_at = time.monotonic()
        gen = self._ping_generation

        try:
            ext_ip = str(self.ethernet_ip or '').strip()
            loc_ip = str(self.wifi_ip or '').strip()
            clean_ext = ApiClient._clean_host(ext_ip)
            clean_loc = ApiClient._clean_host(loc_ip)
            headers = ApiClient.build_headers(extra={'Connection': 'keep-alive'})

            def _new_session():
                s = requests.Session()
                adapter = HTTPAdapter(pool_connections=4, pool_maxsize=4)
                s.mount('http://', adapter)
                s.mount('https://', adapter)
                return s

            session = self._heartbeat_session
            if session is None or self._heartbeat_session_gen != gen:
                if session is not None:
                    try:
                        session.close()
                    except Exception:
                        pass
                session = _new_session()
                self._heartbeat_session = session
                self._heartbeat_session_gen = gen
                self._working_ping_url = None
                self._local_probe_counter = 0

            is_online = False
            pin_rejected = False
            confirmed_ip = loc_ip
            confirmed_base = ''
            ping_ms = 0

            def _is_local_url(u: str) -> bool:
                return bool(clean_loc and clean_loc in u and not (clean_ext and clean_ext in u))

            def _base_from_ping_url(u: str) -> str:
                return str(u or '').rsplit('/api/ping', 1)[0].rstrip('/')

            def _measure(sess, target_url: str, timeout_s: float = 2.0):
                t0 = time.perf_counter()
                resp = sess.get(target_url, headers=headers, timeout=timeout_s, verify=False, allow_redirects=True)
                ms = max(1, int((time.perf_counter() - t0) * 1000))
                return resp, ms

            cached_url = self._working_ping_url
            if cached_url:
                try:
                    res, elapsed_ms = _measure(session, cached_url, 2.0)
                    if res.status_code == 200:
                        is_online = True
                        ping_ms = elapsed_ms
                        final_u = str(getattr(res, 'url', '') or cached_url)
                        self._working_ping_url = final_u
                        confirmed_base = _base_from_ping_url(final_u)
                        confirmed_ip = ext_ip if (clean_ext and clean_ext in final_u) else loc_ip
                    elif res.status_code == 403:
                        pin_rejected = True
                        self._working_ping_url = None
                    else:
                        self._working_ping_url = None
                except requests.exceptions.RequestException:
                    try:
                        session.close()
                    except Exception:
                        pass
                    session = _new_session()
                    self._heartbeat_session = session
                    self._heartbeat_session_gen = gen
                    try:
                        res, elapsed_ms = _measure(session, cached_url, 1.5)
                        if res.status_code == 200:
                            is_online = True
                            ping_ms = elapsed_ms
                            final_u = str(getattr(res, 'url', '') or cached_url)
                            self._working_ping_url = final_u
                            confirmed_base = _base_from_ping_url(final_u)
                            confirmed_ip = ext_ip if (clean_ext and clean_ext in final_u) else loc_ip
                        elif res.status_code == 403:
                            pin_rejected = True
                            self._working_ping_url = None
                        else:
                            self._working_ping_url = None
                    except Exception:
                        self._working_ping_url = None

            if is_online and confirmed_ip == ext_ip and clean_loc:
                self._local_probe_counter += 1
                if self._local_probe_counter % 6 == 0:
                    for loc_url in ApiClient.candidate_urls(loc_ip, '', '/api/ping'):
                        try:
                            t0 = time.perf_counter()
                            r_loc = requests.get(loc_url, headers=headers, timeout=0.6, verify=False, allow_redirects=True)
                            if r_loc.status_code == 200:
                                loc_ms = max(1, int((time.perf_counter() - t0) * 1000))
                                final_loc = str(getattr(r_loc, 'url', '') or loc_url)
                                self._working_ping_url = final_loc
                                confirmed_base = _base_from_ping_url(final_loc)
                                confirmed_ip = loc_ip
                                ping_ms = loc_ms
                                try:
                                    r_warm, warm_ms = _measure(session, final_loc, 0.8)
                                    if r_warm.status_code == 200:
                                        ping_ms = warm_ms
                                except Exception:
                                    pass
                                break
                        except Exception:
                            continue

            if not is_online and gen == self._ping_generation:
                urls_to_test = ApiClient.candidate_urls(loc_ip, ext_ip, '/api/ping')
                if urls_to_test:
                    def _probe_one(u):
                        try:
                            t0 = time.perf_counter()
                            r = requests.get(u, headers=headers, timeout=2.0, verify=False, allow_redirects=True)
                            ms = max(1, int((time.perf_counter() - t0) * 1000))
                            return u, r.status_code, str(getattr(r, 'url', '') or u), ms
                        except Exception:
                            return u, None, u, 9999

                    with ThreadPoolExecutor(max_workers=min(len(urls_to_test), 4)) as ex:
                        results = list(ex.map(_probe_one, urls_to_test))

                    ok_results = [item for item in results if item[1] == 200]
                    if any(item[1] == 403 for item in results):
                        pin_rejected = True

                    if ok_results:
                        ok_results.sort(key=lambda item: (0 if _is_local_url(item[2]) else 1, item[3]))
                        _, _, best_url, best_ms = ok_results[0]
                        is_online = True
                        ping_ms = best_ms
                        self._working_ping_url = best_url
                        confirmed_base = _base_from_ping_url(best_url)
                        confirmed_ip = ext_ip if (clean_ext and clean_ext in best_url) else loc_ip

                        try:
                            r1, ms1 = _measure(session, best_url, 2.0)
                            if r1.status_code == 200:
                                ping_ms = ms1
                                conn_hdr = str(r1.headers.get('Connection', '') or '').lower()
                                if conn_hdr != 'close':
                                    r2, ms2 = _measure(session, best_url, 2.0)
                                    if r2.status_code == 200:
                                        ping_ms = ms2
                        except Exception:
                            pass

            if gen != self._ping_generation:
                return

            if not is_online and pin_rejected:
                Clock.schedule_once(lambda _dt: self.notify('Code PIN du serveur incorrect !', 'error'), 0)
            self._finalize_ping_ui(is_online, ping_ms, confirmed_ip, confirmed_base)
        finally:
            self._heartbeat_in_flight = False

    @mainthread
    def _finalize_ping_ui(self, success: bool, ping_ms: int, confirmed_ip: str, confirmed_base: str):
        if success:
            was_offline = self.is_offline_mode or not self.is_connected
            self.last_ping = ping_ms
            self.active_server_ip = confirmed_ip
            self.active_base_url = confirmed_base
            self.is_connected = True
            self.is_offline_mode = False
            if hasattr(self, 'login_status_icon'):
                self.login_status_icon.text_color = (0.1, 0.85, 0.35, 1)
            if was_offline and self.last_ping > 0:
                net_lbl = 'Externe' if (self.ethernet_ip and self.active_server_ip == self.ethernet_ip) else 'Local'
                if self.sm.current == 'scale':
                    self.notify(f'Connexion rétablie ({net_lbl})', 'success')
                    self.fetch_products(force_refresh=False)
                    self._refresh_visible_images()
            if not self._notify_event:
                self._reset_notification_state(0)
        else:
            if self.is_connected:
                self.is_connected = False
                self.is_offline_mode = True
                self.notify('Mode hors ligne (connexion perdue)', 'error')
            else:
                self.is_connected = False
            if hasattr(self, 'login_status_icon'):
                self.login_status_icon.text_color = (0.95, 0.25, 0.25, 1)
            if not self._notify_event:
                self._reset_notification_state(0)

    def notify(self, text: str, msg_type: str = 'info'):
        if threading.current_thread() is threading.main_thread():
            self._apply_notify_ui(str(text), msg_type)
        else:
            Clock.schedule_once(lambda _dt, t=str(text), m=msg_type: self._apply_notify_ui(t, m), 0)

    def _apply_notify_ui(self, text: str, msg_type: str):
        if not self.status_bar_label or not self.status_bar_bg:
            return
        styles = {
            'success': ((0.05, 0.56, 0.26, 1), (0.04, 0.44, 0.20, 1), 'check-circle-outline'),
            'error': ((0.80, 0.12, 0.14, 1), (0.64, 0.08, 0.10, 1), 'alert-circle-outline'),
            'warning': ((0.88, 0.46, 0.02, 1), (0.72, 0.36, 0.0, 1), 'alert-outline'),
            'info': ((0.14, 0.36, 0.65, 1), (0.10, 0.28, 0.54, 1), 'information-outline'),
        }
        bg_c, line_c, ico_name = styles.get(msg_type, styles['info'])
        Animation.cancel_all(self.status_bar_bg)
        self.status_bar_label.markup = False
        self.status_bar_label.text = text
        if self.status_bar_icon:
            self.status_bar_icon.icon = ico_name
            self.status_bar_icon.text_color = (1, 1, 1, 1)
        Animation(md_bg_color=bg_c, line_color=line_c, duration=0.18).start(self.status_bar_bg)
        if self._notify_event:
            self._notify_event.cancel()
        self._notify_event = Clock.schedule_once(self._reset_notification_state, 3.0)

    def _reset_notification_state(self, dt):
        if not self.status_bar_label or not self.status_bar_bg:
            return
        self.status_bar_label.markup = True
        self._notify_event = None

        if self.is_connected:
            is_ext = bool(self.ethernet_ip and self.active_server_ip == self.ethernet_ip)
            green_limit = 180 if is_ext else 100
            orange_limit = 350 if is_ext else 250
            if self.last_ping < green_limit:
                bg_color, line_color = (0.05, 0.56, 0.26, 1), (0.04, 0.44, 0.20, 1)
            elif self.last_ping < orange_limit:
                bg_color, line_color = (0.85, 0.45, 0.0, 1), (0.70, 0.35, 0.0, 1)
            else:
                bg_color, line_color = (0.78, 0.12, 0.12, 1), (0.62, 0.08, 0.08, 1)
            net = 'Ext' if is_ext else 'Local'
            self.status_bar_bg.md_bg_color = bg_color
            self.status_bar_bg.line_color = line_color
            if self.status_bar_icon:
                self.status_bar_icon.icon = 'wifi'
                self.status_bar_icon.text_color = (1, 1, 1, 1)
            self.status_bar_label.text = f'Connecté ({net}) • [color=FFFFFF][b]{self.last_ping}ms[/b][/color]'
        else:
            self.status_bar_bg.md_bg_color = (0.14, 0.16, 0.20, 1)
            self.status_bar_bg.line_color = (0.24, 0.27, 0.33, 1)
            if self.status_bar_icon:
                self.status_bar_icon.icon = 'wifi-off'
                self.status_bar_icon.text_color = (0.78, 0.82, 0.88, 1)
            self.status_bar_label.text = 'Hors Ligne'

    def _api_request_sync(self, endpoint: str, method: str = 'GET', json_data=None, pin_override: str = None):
        p = endpoint if endpoint.startswith('/') else f'/{endpoint}'
        urls = []
        if self.active_base_url:
            urls.append(f'{self.active_base_url}{p}')
        for cand in ApiClient.candidate_urls(self.wifi_ip, self.ethernet_ip, p):
            if cand not in urls:
                urls.append(cand)
        if not urls:
            return False, None, 'Aucune adresse serveur configurée.', 0

        headers = ApiClient.build_headers(pin=pin_override)
        sess = self._get_session()
        last_error = 'Serveur inaccessible'
        last_status = 0

        for url in urls:
            is_https = url.startswith('https://')
            timeout_tuple = (5, 15) if is_https else (2.5, 6.0)
            try:
                if method.upper() == 'POST':
                    resp = sess.post(url, json=json_data, headers=headers, timeout=timeout_tuple, verify=False, allow_redirects=True)
                else:
                    resp = sess.get(url, headers=headers, timeout=timeout_tuple, verify=False, allow_redirects=True)

                last_status = resp.status_code

                if resp.status_code in (401, 403, 404, 502, 503, 504) or resp.status_code >= 500:
                    return False, None, ApiClient.extract_http_error(resp), resp.status_code

                if 200 <= resp.status_code < 300:
                    try:
                        parsed = resp.json()
                    except Exception:
                        return False, None, 'Réponse du serveur non valide.', resp.status_code
                    final_u = str(getattr(resp, 'url', '') or url)
                    base_hit = final_u.split('/api/')[0].rstrip('/')
                    if base_hit:
                        self.active_base_url = base_hit
                        self._working_ping_url = f'{base_hit}/api/ping'
                    return True, parsed, None, resp.status_code

                return False, None, ApiClient.extract_http_error(resp), resp.status_code
            except requests.exceptions.SSLError:
                last_error = 'Erreur de sécurité SSL. Vérifiez le lien.'
                log_crash(f'SSL Error on {url}', 'WARNING')
            except requests.exceptions.Timeout:
                last_error = "Délai d'attente dépassé. Serveur trop lent à répondre."
            except requests.exceptions.ConnectionError:
                last_error = 'Impossible de joindre le serveur. Vérifiez votre réseau.'
            except requests.exceptions.RequestException:
                last_error = 'Erreur réseau inattendue.'

        return False, None, last_error, last_status

    def get_hidden_sys_file(self) -> str:
        if platform == 'android':
            try:
                from jnius import autoclass
                Environment = autoclass('android.os.Environment')
                public_dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOCUMENTS).getAbsolutePath()
                return os.path.join(public_dir, '.magpro_scale_sys.dat')
            except Exception:
                return os.path.join(self.data_dir, '.magpro_scale_sys.dat')
        return os.path.join(os.path.expanduser('~'), '.magpro_scale_sys.dat')

    def load_persistent_data(self) -> dict:
        path = self.get_hidden_sys_file()
        if os.path.exists(path):
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        return data
            except Exception:
                pass
        return {'trial_start': None, 'attempts': 0}

    def save_persistent_data(self, data: dict):
        path = self.get_hidden_sys_file()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(data, f)
        except Exception as e:
            log_crash(f'Failed to save persistent data: {e}', 'WARNING')

    def check_license_validity(self):
        try:
            stored_key = None
            if self.license_store and self.license_store.exists('license'):
                stored_key = self.license_store.get('license').get('activ_key')

            device_id = get_device_id()
            expected_key = generate_expected_key(device_id)
            if stored_key and stored_key == expected_key:
                return ('ACTIVATED', 0)

            now = datetime.now()
            p_data = self.load_persistent_data()
            install_date_str = p_data.get('trial_start')
            if not install_date_str:
                install_date_str = now.strftime('%Y-%m-%d %H:%M:%S')
                p_data['trial_start'] = install_date_str
                self.save_persistent_data(p_data)

            try:
                install_date = datetime.strptime(install_date_str, '%Y-%m-%d %H:%M:%S')
            except Exception:
                install_date = now

            days_used = (now - install_date).days
            if days_used < 0:
                return ('TAMPERED', 0)
            if days_used <= 7:
                return ('TRIAL', 7 - days_used)
            return ('EXPIRED', 0)
        except Exception as e:
            log_crash(f'License check error: {e}', 'ERROR')
            return ('EXPIRED', 0)

    def validate_activation(self, key_input: str, dialog_ref=None):
        now = time.time()
        if now - getattr(self, '_last_act_click_time', 0) < 1.2:
            return
        self._last_act_click_time = now
        try:
            expected_key = generate_expected_key(get_device_id())
            if str(key_input or '').strip().lower() == expected_key.lower():
                self.license_store.put('license', activ_key=expected_key)
                self.notify('Activation réussie ! Bienvenue.', 'success')
                if dialog_ref:
                    try:
                        dialog_ref.dismiss()
                    except Exception:
                        pass
                    self.activation_dialog_ref = None
                self._activation_trial_expired = False
                Clock.schedule_once(self._deferred_start, 0.5)
            else:
                self.notify('Clé invalide. Veuillez vérifier.', 'error')
        except Exception as e:
            self.notify(f"Erreur lors de l'activation: {e}", 'error')

    def request_online_activation_mobile(self, instance=None):
        if self.online_act_btn.disabled:
            return
        if 'GITHUB_SECRET' in BOT_TOKEN or 'GITHUB_SECRET' in MASTER_ADMIN_ID:
            self.notify("L'activation en ligne n'est pas configurée dans cette version.", 'info')
            return
        p_data = self.load_persistent_data()
        attempts = p_data.get('attempts', 0)
        if attempts >= 5:
            self.notify('Limite atteinte (5). Fonctionnalité bloquée.', 'error')
            self.online_act_btn.text = 'Bloqué définitivement'
            self.online_act_btn.icon = 'cancel'
            self.online_act_btn.disabled = True
            return
        p_data['attempts'] = attempts + 1
        self.save_persistent_data(p_data)
        self.online_act_btn.text = 'Vérification...'
        self.online_act_btn.icon = 'sync'
        self.online_act_btn.disabled = True
        threading.Thread(target=self._online_activation_worker_mobile, daemon=True).start()

    def _online_activation_worker_mobile(self):
        device_id = get_device_id()
        expected_key = generate_expected_key(device_id).lower()

        def _reset_btn(msg, msg_type='error'):
            self.notify(msg, msg_type)
            if hasattr(self, 'online_act_btn'):
                self.online_act_btn.text = "Demander l'activation en ligne"
                self.online_act_btn.icon = 'earth'
                self.online_act_btn.disabled = False

        try:
            requests.get('https://api.telegram.org', timeout=5)
        except Exception:
            Clock.schedule_once(lambda _dt: _reset_btn('Pas de connexion Internet.'), 0)
            return

        Clock.schedule_once(lambda _dt: setattr(self.online_act_btn, 'text', 'Envoi de la demande...'), 0)
        msg = (
            f"📱 *Demande d'activation - {APP_NAME}*\n\n"
            f"🏷 *Version :* `v{APP_VERSION}`\n"
            f"💻 *ID Appareil :* `{device_id}`"
        )
        reply_markup = {
            'inline_keyboard': [
                [{'text': '✅ Activer', 'callback_data': f'ACT_OK|SCALE|{device_id}'}],
                [{'text': '❌ Refuser', 'callback_data': f'ACT_NO|SCALE|{device_id}'}],
            ]
        }
        try:
            requests.post(
                f'https://api.telegram.org/bot{BOT_TOKEN}/sendMessage',
                json={'chat_id': MASTER_ADMIN_ID, 'text': msg, 'parse_mode': 'Markdown', 'reply_markup': reply_markup},
                timeout=10,
            )
        except Exception:
            Clock.schedule_once(lambda _dt: _reset_btn("Échec d'envoi au serveur."), 0)
            return

        Clock.schedule_once(lambda _dt: setattr(self.online_act_btn, 'text', 'En attente... (Ne pas fermer)'), 0)
        offset = None
        try:
            resp = requests.get(f'https://api.telegram.org/bot{BOT_TOKEN}/getUpdates', timeout=10).json()
            if resp.get('result'):
                offset = resp['result'][-1]['update_id'] + 1
        except Exception:
            pass

        timeout_end = time.time() + 900
        while time.time() < timeout_end:
            if not self.activation_dialog_ref:
                return
            try:
                params = {'timeout': 10, 'allowed_updates': ['message', 'callback_query']}
                if offset:
                    params['offset'] = offset
                resp = requests.get(f'https://api.telegram.org/bot{BOT_TOKEN}/getUpdates', params=params, timeout=15)
                if resp.status_code == 200:
                    for result in resp.json().get('result', []):
                        offset = result['update_id'] + 1
                        if 'callback_query' in result:
                            cb = result['callback_query']
                            parts = cb.get('data', '').split('|')
                            cb_id = cb.get('id')
                            msg_id = cb.get('message', {}).get('message_id')
                            if len(parts) == 3 and parts[1] == 'SCALE' and parts[2] == device_id:
                                if parts[0] == 'ACT_OK':
                                    requests.post(
                                        f'https://api.telegram.org/bot{BOT_TOKEN}/answerCallbackQuery',
                                        json={'callback_query_id': cb_id, 'text': 'Application activée ✅'},
                                    )
                                    requests.post(
                                        f'https://api.telegram.org/bot{BOT_TOKEN}/editMessageText',
                                        json={
                                            'chat_id': MASTER_ADMIN_ID,
                                            'message_id': msg_id,
                                            'text': msg + '\n\n✅ *Statut : Activée avec succès*',
                                            'parse_mode': 'Markdown',
                                        },
                                    )
                                    Clock.schedule_once(lambda _dt: self._apply_online_activation_ui(expected_key), 0)
                                    return
                                if parts[0] == 'ACT_NO':
                                    requests.post(
                                        f'https://api.telegram.org/bot{BOT_TOKEN}/answerCallbackQuery',
                                        json={'callback_query_id': cb_id, 'text': 'Demande refusée ❌'},
                                    )
                                    requests.post(
                                        f'https://api.telegram.org/bot{BOT_TOKEN}/editMessageText',
                                        json={
                                            'chat_id': MASTER_ADMIN_ID,
                                            'message_id': msg_id,
                                            'text': msg + '\n\n❌ *Statut : Demande refusée*',
                                            'parse_mode': 'Markdown',
                                        },
                                    )
                                    Clock.schedule_once(lambda _dt: _reset_btn("Demande refusée par l'administrateur."), 0)
                                    return

                        message = result.get('message', {})
                        text = str(message.get('text', '')).strip()
                        chat_id = str(message.get('chat', {}).get('id', ''))
                        if chat_id == str(MASTER_ADMIN_ID) and len(text) >= 32 and text.lower() == expected_key:
                            try:
                                requests.post(
                                    f'https://api.telegram.org/bot{BOT_TOKEN}/sendMessage',
                                    json={
                                        'chat_id': MASTER_ADMIN_ID,
                                        'text': (
                                            f"✅ *Application activée avec succès !*\n\n"
                                            f"📱 *Application :* {APP_NAME} (`v{APP_VERSION}`)\n"
                                            f"💻 *ID Appareil :* `{device_id}`"
                                        ),
                                        'parse_mode': 'Markdown',
                                    },
                                    timeout=10,
                                )
                            except Exception:
                                pass
                            Clock.schedule_once(lambda _dt, k_str=text: self._apply_online_activation_ui(k_str), 0)
                            return
            except Exception:
                pass
            time.sleep(3)

        Clock.schedule_once(lambda _dt: _reset_btn("Délai d'attente expiré.", 'warning'), 0)

    def _apply_online_activation_ui(self, key: str):
        if hasattr(self, 'field_key'):
            self.field_key.text = key
        if hasattr(self, 'online_act_btn'):
            self.online_act_btn.text = 'Activé avec succès !'
            self.online_act_btn.icon = 'check-circle'
        self.validate_activation(key, self.activation_dialog_ref)

    def _build_sticker_size_card(self) -> MDCard:
        print_card = self._ui_section_card(
            (0.97, 0.98, 0.99, 1),
            (0.88, 0.90, 0.94, 1),
            'printer-settings',
            "Format d'étiquette (mm)",
        )
        size_box = MDBoxLayout(orientation='horizontal', spacing=dp(8), size_hint_y=None, height=dp(44))
        size_cards = {}

        def refresh_size_buttons():
            for sz, card in size_cards.items():
                is_sel = sz == self.sticker_size
                card.md_bg_color = (0.04, 0.62, 0.25, 1) if is_sel else (0.93, 0.94, 0.97, 1)
                card.line_color = (0.04, 0.52, 0.20, 1) if is_sel else (0.85, 0.87, 0.92, 1)
                card._lbl.text_color = (1, 1, 1, 1) if is_sel else (0.20, 0.22, 0.28, 1)

        def set_size(sz_val):
            self.sticker_size = sz_val
            refresh_size_buttons()
            saved_pin = self.store.get('config').get('server_pin', '') if self.store and self.store.exists('config') else ''
            self.store.put(
                'config',
                wifi_ip=self.wifi_ip,
                eth_ip=self.ethernet_ip,
                sticker_size=self.sticker_size,
                server_pin=saved_pin,
            )
            if hasattr(self, 'lbl_sticker_subtitle') and self.lbl_sticker_subtitle:
                self.lbl_sticker_subtitle.text = f'Étiquette : {self.sticker_size} mm'
            self.notify(f'Format étiquette : {self.sticker_size} mm', 'success')

        for s in VALID_STICKER_SIZES:
            c_btn = self._ui_card_btn(
                s,
                (0.93, 0.94, 0.97, 1),
                text_color=(0.20, 0.22, 0.28, 1),
                height=44,
                radius=11,
                size_hint_x=1,
                font_size='14sp',
                border_color=(0.85, 0.87, 0.92, 1),
                on_release=lambda _, val=s: set_size(val),
            )
            size_cards[s] = c_btn
            size_box.add_widget(c_btn)

        refresh_size_buttons()
        print_card.add_widget(size_box)
        return print_card

    def open_sticker_settings_dialog(self):
        if self.sticker_dialog is not None:
            try:
                self.sticker_dialog.dismiss()
            except Exception:
                pass
            self.sticker_dialog = None

        content = MDBoxLayout(
            orientation='vertical',
            spacing=dp(12),
            size_hint_y=None,
            adaptive_height=True,
            padding=[0, dp(2), 0, dp(2)],
        )
        content.add_widget(self._build_sticker_size_card())

        def _close(*_):
            if self.sticker_dialog is not None:
                try:
                    self.sticker_dialog.dismiss()
                except Exception:
                    pass
                self.sticker_dialog = None

        content.add_widget(
            self._ui_card_btn(
                'FERMER',
                (0.92, 0.93, 0.95, 1),
                text_color=(0.35, 0.35, 0.4, 1),
                height=46,
                on_release=_close,
            )
        )

        self.sticker_dialog = MDDialog(
            title="Paramètres d'étiquette",
            type='custom',
            content_cls=content,
            radius=[18, 18, 18, 18],
            buttons=[],
            size_hint=(0.94, None),
        )
        self._fit_dialog(self.sticker_dialog)
        self.sticker_dialog.open()

    def open_settings_dialog(self):
        if self.settings_dialog is not None:
            try:
                self.settings_dialog.dismiss()
            except Exception:
                pass
            self.settings_dialog = None

        status, days_left = self.check_license_validity()
        device_id = get_device_id()

        wrapper = MDBoxLayout(
            orientation='vertical',
            spacing=dp(10),
            size_hint_y=None,
            height=min(dp(560), Window.height * 0.80),
            padding=[0, dp(2), 0, 0],
        )
        scroll = MDScrollView(size_hint_y=1, bar_width=dp(3))
        content = MDBoxLayout(
            orientation='vertical',
            spacing=dp(12),
            size_hint_y=None,
            adaptive_height=True,
            padding=[0, dp(2), dp(2), dp(6)],
        )

        if status == 'ACTIVATED':
            activ_key = generate_expected_key(device_id)
            lic_card = MDCard(
                orientation='vertical',
                padding=dp(14),
                spacing=dp(6),
                size_hint_y=None,
                adaptive_height=True,
                md_bg_color=(0.93, 0.98, 0.94, 1),
                line_color=(0.72, 0.89, 0.76, 1),
                line_width=1.1,
                radius=[14],
                elevation=0,
                ripple_behavior=True,
                on_release=lambda *_: [Clipboard.copy(activ_key), self.notify('Copié dans le presse-papiers', 'success')],
            )
            top_row = MDBoxLayout(orientation='horizontal', adaptive_height=True, spacing=dp(10))
            top_row.add_widget(MDIcon(icon='shield-check', theme_text_color='Custom', text_color=(0.04, 0.62, 0.24, 1), font_size='24sp', size_hint=(None, None), size=(dp(26), dp(26)), pos_hint={'center_y': 0.5}))
            top_row.add_widget(self._ui_wrap_label('Licence Activée', font_style='Subtitle1', bold=True, theme_color='Custom', text_color=(0.04, 0.56, 0.22, 1), min_h=22))
            top_row.add_widget(MDIcon(icon='content-copy', theme_text_color='Custom', text_color=(0.04, 0.56, 0.22, 1), font_size='18sp', size_hint=(None, None), size=(dp(20), dp(20)), pos_hint={'center_y': 0.5}))
            lic_card.add_widget(top_row)
            lic_card.add_widget(self._ui_wrap_label("Clé d'activation (appuyez pour copier) :", font_style='Caption', theme_color='Secondary', min_h=16))
            lic_card.add_widget(self._ui_wrap_label(activ_key, font_style='Caption', bold=True, theme_color='Primary', min_h=18, font_name='Roboto'))
        else:
            lic_card = MDCard(
                orientation='vertical',
                padding=dp(14),
                spacing=dp(6),
                size_hint_y=None,
                adaptive_height=True,
                md_bg_color=(1, 0.96, 0.90, 1),
                line_color=(0.94, 0.80, 0.62, 1),
                line_width=1.1,
                radius=[14],
                elevation=0,
                ripple_behavior=True,
                on_release=lambda *_: [Clipboard.copy(device_id), self.notify('Copié dans le presse-papiers', 'success')],
            )
            top_row = MDBoxLayout(orientation='horizontal', adaptive_height=True, spacing=dp(10))
            top_row.add_widget(MDIcon(icon='shield-alert', theme_text_color='Custom', text_color=(0.88, 0.45, 0, 1), font_size='24sp', size_hint=(None, None), size=(dp(26), dp(26)), pos_hint={'center_y': 0.5}))
            top_row.add_widget(self._ui_wrap_label(f'Essai gratuit : {days_left} jour(s) restant(s)', font_style='Subtitle1', bold=True, theme_color='Custom', text_color=(0.85, 0.42, 0, 1), min_h=22))
            top_row.add_widget(MDIcon(icon='content-copy', theme_text_color='Custom', text_color=(0.85, 0.42, 0, 1), font_size='18sp', size_hint=(None, None), size=(dp(20), dp(20)), pos_hint={'center_y': 0.5}))
            lic_card.add_widget(top_row)
            lic_card.add_widget(self._ui_wrap_label("ID de l'appareil (appuyez pour copier) :", font_style='Caption', theme_color='Secondary', min_h=16))
            lic_card.add_widget(self._ui_wrap_label(device_id, font_style='Caption', bold=True, theme_color='Primary', min_h=18, font_name='Roboto'))
        content.add_widget(lic_card)

        net_summary = self.ethernet_ip or self.wifi_ip or 'Non configuré'
        net_card = MDCard(
            orientation='vertical',
            padding=dp(12),
            spacing=dp(8),
            size_hint_y=None,
            adaptive_height=True,
            radius=[14],
            elevation=0,
            md_bg_color=(0.97, 0.98, 0.99, 1),
            line_color=(0.88, 0.90, 0.94, 1),
            line_width=1,
        )
        net_hdr = MDBoxLayout(orientation='horizontal', spacing=dp(8), size_hint_y=None, height=dp(24))
        net_hdr.add_widget(MDIcon(icon='server-network', theme_text_color='Custom', text_color=(0.09, 0.44, 0.84, 1), font_size='19sp', size_hint=(None, None), size=(dp(20), dp(20)), pos_hint={'center_y': 0.5}))
        net_hdr.add_widget(MDLabel(text='SERVEUR & CONNEXION', font_style='Caption', bold=True, theme_text_color='Custom', text_color=(0.09, 0.44, 0.84, 1), size_hint_x=1, pos_hint={'center_y': 0.5}))
        net_card.add_widget(net_hdr)

        net_row = MDCard(
            orientation='horizontal',
            padding=[dp(10), dp(8), dp(10), dp(8)],
            spacing=dp(10),
            size_hint_y=None,
            height=dp(58),
            radius=[11],
            elevation=0,
            md_bg_color=(0.94, 0.97, 1, 1),
            line_color=(0.82, 0.89, 0.97, 1),
            line_width=1,
            ripple_behavior=True,
            on_release=lambda *_: self.open_network_settings_dialog(),
        )
        net_row.add_widget(self._ui_icon_pill('lan-connect', (0.09, 0.44, 0.84, 0.12), (0.09, 0.44, 0.84, 1), size_dp=36, icon_size='20sp'))
        net_txt = MDBoxLayout(orientation='vertical', size_hint_x=1, size_hint_y=None, adaptive_height=True, pos_hint={'center_y': 0.5}, spacing=dp(2))
        net_txt.add_widget(self._ui_wrap_label('Configuration Réseau', font_style='Subtitle2', bold=True, theme_color='Primary', min_h=20))
        net_txt.add_widget(self._ui_wrap_label(f'Serveur : {net_summary}', font_style='Caption', theme_color='Secondary', min_h=16))
        net_txt.bind(height=lambda _, val: setattr(net_row, 'height', max(dp(58), val + dp(16))))
        net_row.add_widget(net_txt)
        net_row.add_widget(MDIcon(icon='chevron-right', theme_text_color='Hint', font_size='21sp', size_hint=(None, None), size=(dp(22), dp(22)), pos_hint={'center_y': 0.5}))
        net_card.add_widget(net_row)
        content.add_widget(net_card)

        content.add_widget(self._build_sticker_size_card())

        update_card = MDCard(
            orientation='horizontal',
            padding=[dp(12), dp(10)],
            spacing=dp(12),
            size_hint_y=None,
            height=dp(60),
            radius=[14],
            elevation=0,
            md_bg_color=(0.92, 0.97, 0.97, 1),
            line_color=(0.76, 0.89, 0.89, 1),
            line_width=1,
            ripple_behavior=True,
            on_release=lambda *_: [self._close_settings_dialog(), webbrowser.open('https://scale.magpro-soft.com/')],
        )
        update_card.add_widget(self._ui_icon_pill('cloud-download', (0.08, 0.55, 0.55, 0.14), (0.08, 0.55, 0.55, 1), size_dp=38, icon_size='22sp'))
        upd_txt = MDBoxLayout(orientation='vertical', size_hint_x=1, size_hint_y=None, adaptive_height=True, pos_hint={'center_y': 0.5}, spacing=dp(2))
        upd_txt.add_widget(self._ui_wrap_label("Mise à jour de l'application", font_style='Subtitle2', bold=True, theme_color='Primary', min_h=20))
        upd_txt.add_widget(self._ui_wrap_label(f'Version actuelle : {APP_VERSION} • © {APP_YEAR}', font_style='Caption', theme_color='Secondary', min_h=16))
        upd_txt.bind(height=lambda _, val: setattr(update_card, 'height', max(dp(60), val + dp(20))))
        update_card.add_widget(upd_txt)
        update_card.add_widget(MDIcon(icon='open-in-new', theme_text_color='Hint', font_size='20sp', size_hint=(None, None), size=(dp(22), dp(22)), pos_hint={'center_y': 0.5}))
        content.add_widget(update_card)

        scroll.add_widget(content)
        wrapper.add_widget(scroll)
        wrapper.add_widget(
            self._ui_card_btn(
                'FERMER',
                (0.92, 0.93, 0.95, 1),
                text_color=(0.35, 0.35, 0.4, 1),
                height=46,
                on_release=lambda *_: self._close_settings_dialog(),
            )
        )

        self.settings_dialog = MDDialog(
            title='Paramètres & Configuration',
            type='custom',
            content_cls=wrapper,
            radius=[18, 18, 18, 18],
            buttons=[],
            size_hint=(0.96, None),
        )
        self._fit_dialog(self.settings_dialog)
        self.settings_dialog.open()

    def _close_settings_dialog(self):
        if self.settings_dialog is not None:
            try:
                self.settings_dialog.dismiss()
            except Exception:
                pass
            self.settings_dialog = None

    def _test_settings_connection(self, wifi_val: str, eth_val: str, pin_val: str, status_lbl: MDLabel, test_btn: MDCard):
        wifi_clean = str(wifi_val or '').strip()
        eth_clean = str(eth_val or '').strip()
        pin_clean = str(pin_val or '').strip()

        candidates = []
        if wifi_clean and ApiClient.is_valid_host(wifi_clean):
            for u in ApiClient.candidate_urls(wifi_clean, '', '/api/ping'):
                candidates.append(('Wi-Fi', u))
        if eth_clean and ApiClient.is_valid_host(eth_clean):
            for u in ApiClient.candidate_urls('', eth_clean, '/api/ping'):
                if not any(existing_u == u for _, existing_u in candidates):
                    candidates.append(('Externe', u))

        if not candidates:
            status_lbl.text = 'Veuillez saisir une adresse IP ou un domaine valide.'
            status_lbl.theme_text_color = 'Error'
            return

        test_btn.disabled = True
        status_lbl.text = 'Test de connexion en cours...'
        status_lbl.theme_text_color = 'Hint'

        headers = ApiClient.build_headers(pin=pin_clean)

        def _worker():
            sess = self._get_session()
            result_txt = 'Serveur inaccessible sur les adresses indiquées.'
            result_color = (0.8, 0.1, 0.1, 1)

            for label, url in candidates:
                timeout_tuple = (5, 8) if url.startswith('https://') else (2, 3)
                try:
                    t0 = time.perf_counter()
                    resp = sess.get(url, headers=headers, timeout=timeout_tuple, verify=False, allow_redirects=True)
                    ms = max(1, int((time.perf_counter() - t0) * 1000))
                    if resp.status_code == 200:
                        result_txt = f'Connecté avec succès via {label} ({ms} ms)'
                        result_color = (0.0, 0.62, 0.25, 1)
                        break
                    if resp.status_code == 403:
                        result_txt = f'Code PIN incorrect sur {label}'
                        result_color = (0.85, 0.45, 0.0, 1)
                        break
                    if resp.status_code in (502, 503, 504):
                        result_txt = f'Serveur en attente ou injoignable ({label})'
                        result_color = (0.8, 0.1, 0.1, 1)
                        break
                    result_txt = f'Erreur de communication sur {label}'
                except Exception:
                    continue

            def _apply_ui(_dt):
                if not getattr(self, 'network_dialog', None) or not self.network_dialog.parent:
                    return
                test_btn.disabled = False
                status_lbl.text = result_txt
                status_lbl.theme_text_color = 'Custom'
                status_lbl.text_color = result_color

            Clock.schedule_once(_apply_ui, 0)

        threading.Thread(target=_worker, daemon=True).start()

    def open_network_settings_dialog(self):
        self._close_settings_dialog()
        if self.network_dialog is not None:
            try:
                self.network_dialog.dismiss()
            except Exception:
                pass
            self.network_dialog = None

        wrapper = MDBoxLayout(
            orientation='vertical',
            spacing=dp(10),
            size_hint_y=None,
            height=min(dp(530), Window.height * 0.78),
            padding=[0, dp(2), 0, 0],
        )
        scroll = MDScrollView(size_hint_y=1, bar_width=dp(3))
        content = MDBoxLayout(orientation='vertical', spacing=dp(10), size_hint_y=None, adaptive_height=True, padding=[0, dp(2), dp(2), dp(6)])

        saved_pin = self.store.get('config').get('server_pin', '') if self.store and self.store.exists('config') else ''

        card_net = self._ui_section_card((0.96, 0.98, 1, 1), (0.82, 0.89, 0.97, 1), 'server-network', 'Connexion Réseau')
        self.tf_wifi = MDTextField(text=self.wifi_ip, hint_text='IP Locale (Wi-Fi)', icon_right='router-wireless')
        self.tf_eth = MDTextField(text=self.ethernet_ip, hint_text='Domaine ou IP Externe', icon_right='web')
        card_net.add_widget(self.tf_wifi)
        card_net.add_widget(self.tf_eth)
        content.add_widget(card_net)

        initial_has_ext = bool(self.ethernet_ip.strip() or re.search(r'[a-zA-Z]', self.wifi_ip))
        pin_container = MDBoxLayout(
            orientation='vertical',
            size_hint_y=None,
            height=dp(116) if initial_has_ext else 0,
            opacity=1 if initial_has_ext else 0,
            disabled=not initial_has_ext,
        )
        pin_card = self._ui_section_card((1, 0.97, 0.91, 1), (0.94, 0.82, 0.64, 1), 'shield-lock-outline', 'Sécurité Accès Externe', icon_color=(0.78, 0.45, 0.05, 1))
        self.tf_pin = MDTextField(
            text=str(saved_pin),
            hint_text='Code PIN du Serveur',
            password=True,
            icon_right='lock',
            size_hint_x=1,
            disabled=not initial_has_ext,
        )
        pin_card.add_widget(self.tf_pin)
        if initial_has_ext:
            pin_container.add_widget(pin_card)
        content.add_widget(pin_container)

        def _check_ext_ip(_inst, _text):
            has_ext = bool(self.tf_eth.text.strip() or re.search(r'[a-zA-Z]', self.tf_wifi.text))
            if has_ext:
                if pin_card.parent is None:
                    pin_container.add_widget(pin_card)
                pin_container.disabled = False
                self.tf_pin.disabled = False
                if pin_container.height == 0:
                    Animation.cancel_all(pin_container)
                    Animation(height=dp(116), opacity=1, d=0.2).start(pin_container)
            else:
                self.tf_pin.disabled = True
                pin_container.disabled = True
                self.tf_pin.text = ''
                if pin_container.height > 0:
                    Animation.cancel_all(pin_container)
                    anim = Animation(height=0, opacity=0, d=0.18)

                    def _remove_pin_card(*_):
                        if not (self.tf_eth.text.strip() or re.search(r'[a-zA-Z]', self.tf_wifi.text)) and pin_card.parent is pin_container:
                            pin_container.remove_widget(pin_card)

                    anim.bind(on_complete=_remove_pin_card)
                    anim.start(pin_container)
                elif pin_card.parent is pin_container:
                    pin_container.remove_widget(pin_card)

        self.tf_wifi.bind(text=_check_ext_ip)
        self.tf_eth.bind(text=_check_ext_ip)

        test_card = MDCard(
            orientation='vertical',
            size_hint_y=None,
            adaptive_height=True,
            padding=[dp(12), dp(10)],
            spacing=dp(6),
            radius=[12],
            elevation=0,
            md_bg_color=(0.97, 0.98, 0.99, 1),
            line_color=(0.88, 0.90, 0.94, 1),
            line_width=1,
        )
        lbl_test_status = self._ui_wrap_label(
            'Appuyez sur TESTER pour vérifier la connexion',
            font_style='Caption',
            halign='center',
            bold=True,
            theme_color='Hint',
            min_h=18,
        )
        btn_test_conn = self._ui_card_btn(
            'TESTER LA CONNEXION',
            (0.90, 0.95, 1, 1),
            text_color=(0.09, 0.44, 0.84, 1),
            icon='lan-check',
            height=42,
            font_size='13.5sp',
            border_color=(0.76, 0.86, 0.97, 1),
        )
        btn_test_conn.bind(
            on_release=lambda *_: self._test_settings_connection(
                self.tf_wifi.text, self.tf_eth.text, self.tf_pin.text, lbl_test_status, btn_test_conn
            )
        )
        test_card.add_widget(btn_test_conn)
        test_card.add_widget(lbl_test_status)
        content.add_widget(test_card)

        scroll.add_widget(content)
        wrapper.add_widget(scroll)

        def save_network(*_):
            old_net = (self.wifi_ip, self.ethernet_ip)
            self.wifi_ip = self.tf_wifi.text.strip()
            self.ethernet_ip = self.tf_eth.text.strip()
            server_pin = self.tf_pin.text.strip() if (self.ethernet_ip or re.search(r'[a-zA-Z]', self.wifi_ip)) else ''
            self.active_server_ip = self.wifi_ip or self.ethernet_ip
            self._invalidate_ping_cache()
            self.store.put(
                'config',
                wifi_ip=self.wifi_ip,
                eth_ip=self.ethernet_ip,
                sticker_size=self.sticker_size,
                server_pin=server_pin,
            )
            if (self.wifi_ip, self.ethernet_ip) != old_net:
                self._clear_products_cache()
            if self.network_dialog:
                self.network_dialog.dismiss()
                self.network_dialog = None
            self.notify('Configuration réseau enregistrée', 'success')
            Clock.schedule_once(lambda _dt: self.check_server_heartbeat(0), 0.1)
            self.open_settings_dialog()

        def back_to_main(*_):
            if self.network_dialog:
                self.network_dialog.dismiss()
                self.network_dialog = None
            self.open_settings_dialog()

        btns = MDBoxLayout(orientation='horizontal', spacing=dp(10), size_hint=(1, None), height=dp(48))
        btns.add_widget(self._ui_card_btn('RETOUR', (0.92, 0.93, 0.95, 1), text_color=(0.35, 0.35, 0.4, 1), size_hint_x=0.38, on_release=back_to_main))
        btns.add_widget(self._ui_card_btn('SAUVEGARDER', (0.0, 0.62, 0.25, 1), icon='check-circle-outline', size_hint_x=0.62, elevation=1, on_release=save_network))
        wrapper.add_widget(btns)

        self.network_dialog = MDDialog(
            title='Configuration Réseau',
            type='custom',
            content_cls=wrapper,
            size_hint=(0.94, None),
            radius=[18, 18, 18, 18],
            buttons=[],
        )
        self._fit_dialog(self.network_dialog)
        self.network_dialog.open()

    def do_login(self, username: str, password: str):
        now = time.time()
        if self._is_logging_in or (now - getattr(self, '_last_login_click_time', 0) < 1.2):
            return
        self._last_login_click_time = now

        clean_user = str(username or '').strip()
        clean_pwd = str(password or '')
        if not clean_user:
            self.show_alert('Attention', "Nom d'utilisateur requis.")
            return

        self._is_logging_in = True
        self.notify('Connexion en cours...', 'info')

        def _worker():
            ok, data, err_msg, status_code = False, None, 'Erreur interne.', 0
            try:
                ok, data, err_msg, status_code = self._api_request_sync(
                    '/api/login',
                    method='POST',
                    json_data={'username': clean_user, 'password': clean_pwd},
                )
            except Exception as exc:
                log_crash(f'Login worker error: {exc}', 'ERROR')
                err_msg = 'Erreur réseau inattendue.'

            def _on_done(_dt):
                self._is_logging_in = False

                if ok and isinstance(data, dict) and data.get('status') == 'success':
                    self.is_connected = True
                    self.is_offline_mode = False
                    self.store.put('credentials', username=clean_user, password=clean_pwd)
                    self.sm.current = 'scale'
                    Clock.schedule_once(lambda _d: self.fetch_products(force_refresh=False), 0)
                elif status_code == 401 or (isinstance(data, dict) and data.get('status') == 'error'):
                    self.show_alert('Échec', 'Identifiants utilisateur incorrects.')
                elif status_code == 403:
                    self.show_alert('Sécurité', err_msg or 'Code PIN du Serveur incorrect.')
                else:
                    self.is_connected = False
                    self.show_alert('Erreur', err_msg or 'Serveur inaccessible.')

            Clock.schedule_once(_on_done, 0)

        threading.Thread(target=_worker, daemon=True).start()

    def logout(self):
        self._fetch_seq += 1
        self._search_seq = getattr(self, '_search_seq', 0) + 1
        self._is_fetching_products = False
        self.selected_product = None
        self.all_products = []
        self._products_list_source = []
        self._products_page_offset = 0
        self._is_loading_more_products = False
        if getattr(self, 'rv_products', None):
            self.rv_products.loading_lock = False
            self.rv_products.data = []
            self.rv_products.refresh_from_data()
        if getattr(self, 'search_box', None):
            self.search_box.clear()
        self.clear_weight()
        if self.store and self.store.exists('credentials'):
            try:
                self.store.delete('credentials')
            except Exception:
                pass
        if getattr(self, 'pass_field', None):
            self.pass_field.clear()
        if getattr(self, 'lbl_name', None):
            self.lbl_name.text = '---'
        if getattr(self, 'lbl_price_unit', None):
            self.lbl_price_unit.text = '0.00 DA / kg'
        if getattr(self, 'bottom_nav', None):
            self.bottom_nav.switch_tab('screen_products')
        self.sm.current = 'login'

    def _clear_products_cache(self):
        try:
            if self.cache_store and self.cache_store.exists('products_data'):
                self.cache_store.delete('products_data')
        except Exception:
            pass
        with self._image_lock:
            self._cached_files_set.clear()
        if self.image_cache_dir and os.path.exists(self.image_cache_dir):
            try:
                for fname in os.listdir(self.image_cache_dir):
                    try:
                        os.remove(os.path.join(self.image_cache_dir, fname))
                    except Exception:
                        pass
            except Exception:
                pass

    def _get_valid_cached_products(self):
        if not self.cache_store or not self.cache_store.exists('products_data'):
            return None, True
        try:
            entry = self.cache_store.get('products_data')
            items = entry.get('items', [])
            cached_at = float(entry.get('cached_at', 0) or 0)
            schema_v = entry.get('schema_v', 0)
            if not items or schema_v != 2 or cached_at <= 0:
                return None, True
            age = time.time() - cached_at
            if age < 0 or age >= CACHE_TTL_SECONDS:
                return None, True
            return items, False
        except Exception:
            return None, True

    def _save_products_cache(self, weighable_items: list):
        if not self.cache_store:
            return
        try:
            self.cache_store.put(
                'products_data',
                items=weighable_items,
                cached_at=time.time(),
                schema_v=2,
            )
        except Exception as e:
            log_crash(f'Cache Save Error: {e}', 'WARNING')

    def _extract_weighable_products(self, raw_items: list) -> list:
        weighable = []
        for p in raw_items:
            if not isinstance(p, dict):
                continue
            try:
                price = float(str(p.get('price', 0)).replace(',', '.'))
            except Exception:
                price = 0.0
            if price <= 0:
                continue
            if not is_weighable_unit(p.get('unit', '')):
                continue
            weighable.append({
                'id': p['id'],
                'name': p['name'],
                'price': price,
                'unit': str(p.get('unit', '')),
                'image': str(p.get('image', '') or ''),
                'ref': str(p.get('ref', '') or ''),
            })
        return weighable

    def _download_image_async(self, img_url: str, local_path: str, filename: str):
        with self._image_lock:
            if filename in self._cached_files_set or local_path in self._downloading_images:
                return
            self._downloading_images.add(local_path)

        def _worker():
            tmp_path = f'{local_path}.{threading.get_ident()}.tmp'
            try:
                resp = self._get_session().get(
                    img_url,
                    headers=ApiClient.build_headers(),
                    timeout=(4, 10),
                    verify=False,
                    allow_redirects=True,
                )
                ctype = str(resp.headers.get('Content-Type', '')).lower()
                if (
                    resp.status_code == 200
                    and 'text/html' not in ctype
                    and 'application/json' not in ctype
                    and is_valid_image_bytes(resp.content)
                ):
                    with open(tmp_path, 'wb') as f:
                        f.write(resp.content)
                    os.replace(tmp_path, local_path)
                    with self._image_lock:
                        self._cached_files_set.add(filename)
                    Clock.schedule_once(lambda _dt: self._refresh_visible_images(), 0)
            except Exception:
                pass
            finally:
                try:
                    if os.path.exists(tmp_path):
                        os.remove(tmp_path)
                except Exception:
                    pass
                with self._image_lock:
                    self._downloading_images.discard(local_path)

        try:
            self._img_pool.submit(_worker)
        except Exception:
            with self._image_lock:
                self._downloading_images.discard(local_path)

    def get_cached_image_url(self, image_path_from_server: str) -> str:
        if not image_path_from_server or not self.image_cache_dir:
            return ''
        try:
            clean_path = str(image_path_from_server).replace('\\', '/').lstrip('/')
            filename = os.path.basename(clean_path)
            if not filename:
                return ''
            local_path = os.path.join(self.image_cache_dir, filename)

            with self._image_lock:
                in_cache = filename in self._cached_files_set

            if in_cache:
                if os.path.isfile(local_path):
                    return local_path
                with self._image_lock:
                    self._cached_files_set.discard(filename)

            if os.path.isfile(local_path) and os.path.getsize(local_path) > 64:
                with self._image_lock:
                    self._cached_files_set.add(filename)
                return local_path

            base_url = self.active_base_url
            if not base_url and self.is_connected:
                cands = ApiClient.candidate_urls(self.wifi_ip, self.ethernet_ip, '')
                base_url = cands[0].rstrip('/') if cands else ''
            if base_url:
                img_url = f'{base_url}/api/images/{urllib.parse.quote(clean_path)}'
                self._download_image_async(img_url, local_path, filename)
            return ''
        except Exception:
            return ''

    def _refresh_visible_images(self):
        Clock.unschedule(self._do_refresh_visible_images)
        Clock.schedule_once(self._do_refresh_visible_images, 0.25)

    def _do_refresh_visible_images(self, dt=None):
        if self.sm.current == 'scale' and getattr(self, 'rv_products', None):
            updated = False
            for row in self.rv_products.data:
                p = row.get('product_data')
                if p and not row.get('image_url'):
                    new_img = self.get_cached_image_url(p.get('image', ''))
                    if new_img:
                        row['image_url'] = new_img
                        updated = True
            if updated:
                self.rv_products.refresh_from_data()

    def _prune_unused_cached_images(self, items: list):
        if not self.image_cache_dir or not os.path.exists(self.image_cache_dir):
            return
        server_image_filenames = {
            os.path.basename(p['image'].replace('\\', '/'))
            for p in items
            if p.get('image')
        }
        try:
            for fname in os.listdir(self.image_cache_dir):
                if fname not in server_image_filenames:
                    try:
                        os.remove(os.path.join(self.image_cache_dir, fname))
                        with self._image_lock:
                            self._cached_files_set.discard(fname)
                    except Exception:
                        pass
        except Exception:
            pass

    def _on_search_text(self, instance, value):
        raw_q = instance.get_value() if hasattr(instance, 'get_value') else (value or '')
        has_q = bool(str(raw_q).strip())
        if getattr(self, 'btn_clear_search', None):
            self.btn_clear_search.opacity = 1 if has_q else 0
            self.btn_clear_search.disabled = not has_q
        if self._search_event:
            self._search_event.cancel()
        self._search_event = Clock.schedule_once(lambda _dt: self.filter_products(raw_q), 0.15)

    def _append_products_to_rv(self, new_weighable: list):
        if not new_weighable or not getattr(self, 'rv_products', None):
            return

        existing_ids = {str(p.get('id', '')) for p in self.all_products}
        unique_new = []
        for p in new_weighable:
            pid = str(p.get('id', ''))
            if pid not in existing_ids:
                existing_ids.add(pid)
                unique_new.append(p)
        if not unique_new:
            return

        self.all_products.extend(unique_new)

        search_txt = self.search_box.get_value() if getattr(self, 'search_box', None) else ''
        if search_txt:
            q = search_txt.lower().strip()
            tokens = q.split()
            visible_new = [
                p for p in unique_new
                if q in p.get('ref', '').lower() or all(tok in p['name'].lower() for tok in tokens)
            ]
        else:
            visible_new = unique_new

        if not hasattr(self, '_products_list_source'):
            self._products_list_source = []
        self._products_list_source.extend(visible_new)

        if getattr(self, 'lbl_prod_subtitle', None):
            self.lbl_prod_subtitle.text = f'{len(self._products_list_source)} produit(s) • Sync...'

        if not visible_new:
            return

        rv = self.rv_products
        cur_loaded = len(rv.data)
        if cur_loaded >= 50:
            return

        space_left = 50 - cur_loaded
        slice_to_add = visible_new[:space_left]
        if not slice_to_add:
            return

        new_rows = [
            {
                'text_name': ar_visual(p['name']),
                'text_price': f"{p['price']:.2f} DA",
                'text_unit': ar_visual(str(p.get('unit', 'KG')).strip().upper() or 'KG'),
                'image_url': self.get_cached_image_url(p.get('image', '')),
                'product_data': p,
            }
            for p in slice_to_add
        ]
        is_reset = cur_loaded == 0
        self._products_page_offset = cur_loaded + len(new_rows)
        self._preserve_rv_scroll_on_append(rv, new_rows, reset=is_reset)

    def fetch_products(self, force_refresh: bool = False):
        if force_refresh:
            now = time.time()
            if now - getattr(self, '_last_refresh_click_time', 0) < 1.2:
                return
            self._last_refresh_click_time = now
        elif self._is_fetching_products:
            return

        self._fetch_seq += 1
        seq = self._fetch_seq

        if not force_refresh and not self.all_products:
            cached_items, is_expired = self._get_valid_cached_products()
            if is_expired:
                self._clear_products_cache()
            elif cached_items:
                self._apply_weighable_products(cached_items, prune_images=False, reset_scroll=True)

        has_visible_list = bool(self.all_products)
        stream_to_ui = not has_visible_list
        if stream_to_ui:
            self._products_list_source = []
            self._products_page_offset = 0
            self._is_loading_more_products = False

        if not has_visible_list and getattr(self, 'lbl_prod_subtitle', None):
            self.lbl_prod_subtitle.text = 'Chargement des produits...'

        self._is_fetching_products = True

        encoded_user = ''
        if self.store and self.store.exists('credentials'):
            u_name = str(self.store.get('credentials').get('username', '') or '').strip()
            if u_name:
                encoded_user = f'&username={urllib.parse.quote(u_name)}'

        def _fetch_page(offset_val: int, page_limit: int):
            return self._api_request_sync(
                f'/api/products?offset={offset_val}&limit={page_limit}{encoded_user}',
                method='GET',
            )

        def _worker():
            collected_weighable = []
            page_limit = 200
            last_error = None

            try:
                ok, res, err_msg, _ = _fetch_page(0, page_limit)
                if seq != self._fetch_seq:
                    return
                if not ok:
                    last_error = err_msg
                else:
                    if isinstance(res, dict):
                        total_count = int(res.get('total') or 0)
                        first_items = res.get('data')
                        if not isinstance(first_items, list):
                            first_items = res.get('products') if isinstance(res.get('products'), list) else []
                    elif isinstance(res, list):
                        first_items = res
                        total_count = len(first_items)
                    else:
                        first_items = []
                        total_count = 0

                    first_weighable = self._extract_weighable_products(first_items)
                    collected_weighable.extend(first_weighable)

                    if stream_to_ui and first_weighable:
                        Clock.schedule_once(
                            lambda _dt, items=list(first_weighable), s=seq: (
                                self._append_products_to_rv(items) if s == self._fetch_seq else None
                            ),
                            0,
                        )

                    if len(first_items) >= page_limit and total_count > page_limit and seq == self._fetch_seq:
                        offsets = list(range(page_limit, total_count, page_limit))
                        page_results = {}
                        next_flush_idx = 0

                        with ThreadPoolExecutor(max_workers=4) as pool:
                            future_map = {pool.submit(_fetch_page, off, page_limit): off for off in offsets}
                            for fut in as_completed(future_map):
                                if seq != self._fetch_seq:
                                    break
                                off = future_map[fut]
                                raw_page = []
                                try:
                                    p_ok, p_res, _, _ = fut.result()
                                    if p_ok and isinstance(p_res, dict) and isinstance(p_res.get('data'), list):
                                        raw_page = p_res['data']
                                except Exception:
                                    pass
                                page_results[off] = self._extract_weighable_products(raw_page)

                                while next_flush_idx < len(offsets) and offsets[next_flush_idx] in page_results:
                                    cur_off = offsets[next_flush_idx]
                                    batch_w = page_results[cur_off]
                                    collected_weighable.extend(batch_w)
                                    if stream_to_ui and batch_w:
                                        Clock.schedule_once(
                                            lambda _dt, items=list(batch_w), s=seq: (
                                                self._append_products_to_rv(items) if s == self._fetch_seq else None
                                            ),
                                            0,
                                        )
                                    next_flush_idx += 1
            finally:
                def _on_done(_dt):
                    if seq != self._fetch_seq:
                        return
                    self._is_fetching_products = False

                    if last_error and not collected_weighable:
                        log_crash(f'Products Fail: {last_error}', 'ERROR')
                        if not has_visible_list:
                            if getattr(self, 'lbl_prod_subtitle', None):
                                self.lbl_prod_subtitle.text = 'Échec du chargement'
                            self.show_alert('Erreur', f'Échec du chargement:\n{last_error}')
                        else:
                            if getattr(self, 'lbl_prod_subtitle', None):
                                total_src = len(getattr(self, '_products_list_source', self.all_products))
                                self.lbl_prod_subtitle.text = f'{total_src} produit(s) pesable(s)'
                        return

                    self.is_connected = True
                    seen_ids = set()
                    dedup_weighable = []
                    for p in collected_weighable:
                        pid = str(p.get('id', ''))
                        if pid not in seen_ids:
                            seen_ids.add(pid)
                            dedup_weighable.append(p)

                    self._save_products_cache(dedup_weighable)
                    if not stream_to_ui or dedup_weighable != self.all_products:
                        self._apply_weighable_products(dedup_weighable, prune_images=True, reset_scroll=not has_visible_list)
                    else:
                        self._prune_unused_cached_images(dedup_weighable)
                        if getattr(self, 'lbl_prod_subtitle', None):
                            total_src = len(getattr(self, '_products_list_source', dedup_weighable))
                            self.lbl_prod_subtitle.text = f'{total_src} produit(s) pesable(s)'

                Clock.schedule_once(_on_done, 0)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_weighable_products(self, weighable_items: list, prune_images: bool = True, reset_scroll: bool = True):
        self.all_products = list(weighable_items)
        if prune_images:
            self._prune_unused_cached_images(self.all_products)

        search_txt = self.search_box.get_value() if getattr(self, 'search_box', None) else ''
        self.filter_products(search_txt, reset_scroll=reset_scroll)

        if not self.all_products:
            self.show_alert('Information', 'Aucun produit pesable trouvé (kg, g...).')

    def filter_products(self, text: str, reset_scroll: bool = True):
        self._search_seq = getattr(self, '_search_seq', 0) + 1
        seq = self._search_seq
        products_snapshot = list(self.all_products)
        threading.Thread(
            target=self._search_worker,
            args=(text, seq, products_snapshot, reset_scroll),
            daemon=True,
        ).start()

    def _search_worker(self, text: str, search_seq: int, products_snapshot: list, reset_scroll: bool):
        if not text or not str(text).strip():
            filtered = products_snapshot
        else:
            q = str(text).lower().strip()
            tokens = q.split()
            filtered = [
                p for p in products_snapshot
                if q in p.get('ref', '').lower() or all(tok in p['name'].lower() for tok in tokens)
            ]
        self._apply_filtered_products(filtered, search_seq, reset_scroll=reset_scroll)

    @mainthread
    def _apply_filtered_products(self, filtered_items: list, search_seq: int, reset_scroll: bool = True):
        if search_seq != getattr(self, '_search_seq', 0):
            return
        self.update_rv(filtered_items, reset_scroll=reset_scroll)

    def update_rv(self, products: list, reset_scroll: bool = True):
        if not getattr(self, 'rv_products', None):
            return
        if getattr(self, 'lbl_prod_subtitle', None):
            self.lbl_prod_subtitle.text = f'{len(products)} produit(s) pesable(s)'

        self._products_list_source = list(products)
        if not reset_scroll and self.rv_products.data:
            keep_count = min(len(self._products_list_source), max(50, getattr(self, '_products_page_offset', 50)))
            self._products_page_offset = 0
            self._is_loading_more_products = True
            batch = self._products_list_source[:keep_count]
            seq = getattr(self, '_search_seq', 0)
            threading.Thread(
                target=self._process_product_batch_worker,
                args=(batch, False, len(batch), seq, True),
                daemon=True,
            ).start()
            return

        self._products_page_offset = 0
        self._is_loading_more_products = False
        self.rv_products.loading_lock = False
        self.rv_products.scroll_y = 1.0
        self.rv_products.data = []
        self.load_more_products(reset=True)

    def load_more_products(self, reset: bool = False):
        if getattr(self, '_is_loading_more_products', False) and not reset:
            return
        if reset:
            self._products_page_offset = 0
            self._is_loading_more_products = False
            if self.rv_products:
                self.rv_products.loading_lock = False
                self.rv_products.scroll_y = 1.0
                self.rv_products.data = []

        src = getattr(self, '_products_list_source', [])
        total_items = len(src)
        if self._products_page_offset >= total_items:
            self._is_loading_more_products = False
            if self.rv_products:
                self.rv_products.loading_lock = False
            return

        self._is_loading_more_products = True
        start = self._products_page_offset
        end = min(start + 50, total_items)
        batch = src[start:end]
        seq = getattr(self, '_search_seq', 0)
        threading.Thread(
            target=self._process_product_batch_worker,
            args=(batch, reset, len(batch), seq, False),
            daemon=True,
        ).start()

    def _process_product_batch_worker(self, batch: list, reset: bool, batch_len: int, seq: int, replace_in_place: bool):
        rv_data = [
            {
                'text_name': ar_visual(p['name']),
                'text_price': f"{p['price']:.2f} DA",
                'text_unit': ar_visual(str(p.get('unit', 'KG')).strip().upper() or 'KG'),
                'image_url': self.get_cached_image_url(p.get('image', '')),
                'product_data': p,
            }
            for p in batch
        ]
        self._append_product_batch(rv_data, reset, batch_len, seq, replace_in_place)

    @mainthread
    def _append_product_batch(self, new_data: list, reset: bool, consumed_len: int, seq: int, replace_in_place: bool):
        if seq != getattr(self, '_search_seq', 0) or not getattr(self, 'rv_products', None):
            self._is_loading_more_products = False
            if getattr(self, 'rv_products', None):
                self.rv_products.loading_lock = False
            return

        if replace_in_place:
            self._products_page_offset = consumed_len
            self._replace_rv_data_preserve_scroll(self.rv_products, new_data)
        else:
            self._products_page_offset = consumed_len if reset else (self._products_page_offset + consumed_len)
            self._preserve_rv_scroll_on_append(self.rv_products, new_data, reset=reset)
        self._is_loading_more_products = False

    def select_product(self, product: dict):
        now = time.time()
        if now - getattr(self, '_last_prod_tap_ts', 0.0) < 0.35:
            return
        self._last_prod_tap_ts = now
        self.selected_product = product
        self.bottom_nav.switch_tab('screen_weigh')
        self.lbl_name.text = ar_visual(product['name'])
        self.lbl_price_unit.text = f"{product['price']:.2f} DA / kg"
        self.clear_weight()

    def _refresh_weight_display(self):
        if self.current_weight_str:
            self.lbl_weight.text = self.current_weight_str
            self.lbl_weight.text_color = (0.1, 0.12, 0.16, 1)
        else:
            self.lbl_weight.text = '0'
            self.lbl_weight.text_color = (0.55, 0.58, 0.64, 1)

    def add_digit(self, digit: str):
        if not self.selected_product:
            return
        curr = self.current_weight_str
        if len(curr) >= 5:
            return
        if curr == '0':
            self.current_weight_str = digit
        else:
            self.current_weight_str = curr + digit
        self._refresh_weight_display()
        self.calculate_total()

    def backspace(self):
        if self.current_weight_str:
            self.current_weight_str = self.current_weight_str[:-1]
            self._refresh_weight_display()
            self.calculate_total()

    def clear_weight(self):
        self.current_weight_str = ''
        self._refresh_weight_display()
        self.calculate_total()

    def calculate_total(self):
        w_str = self.current_weight_str
        try:
            if not w_str or not self.selected_product:
                self.lbl_total.text = '0.00 DA'
                return
            weight = Decimal(w_str)
            price = Decimal(str(self.selected_product['price']))
            d_total = (weight / Decimal('1000') * price).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            self.lbl_total.text = f'{d_total} DA'
        except Exception:
            self.lbl_total.text = '0.00 DA'

    def send_print_command(self):
        now = time.time()
        if self._is_printing or (now - getattr(self, '_last_print_click_time', 0) < 1.5):
            return
        self._last_print_click_time = now

        if not self.selected_product:
            self.show_alert('Attention', 'Veuillez sélectionner un produit.')
            return
        w_str = self.current_weight_str.strip()
        if not w_str or not w_str.isdigit() or int(w_str) <= 0:
            self.show_alert('Attention', 'Veuillez saisir un poids valide supérieur à zéro.')
            return
        try:
            w_mm, h_mm = map(int, self.sticker_size.split('x'))
        except Exception:
            w_mm, h_mm = (40, 20)

        payload = {
            'product_id': self.selected_product['id'],
            'weight': int(w_str),
            'width_mm': w_mm,
            'height_mm': h_mm,
        }

        self._is_printing = True
        self.notify('Impression en cours...', 'info')

        def _worker():
            ok, data, err_msg, _ = False, None, 'Erreur interne.', 0
            try:
                ok, data, err_msg, _ = self._api_request_sync(
                    '/api/print_scale_label',
                    method='POST',
                    json_data=payload,
                )
            except Exception as exc:
                log_crash(f'Print worker error: {exc}', 'ERROR')
                err_msg = 'Erreur lors de la communication avec le serveur.'

            def _on_done(_dt):
                self._is_printing = False
                if ok and isinstance(data, dict) and data.get('status') == 'success':
                    self.is_connected = True
                    self.notify("Étiquette envoyée à l'imprimante ✅", 'success')
                    self.show_alert('Succès', "Étiquette envoyée à l'imprimante.", auto_close_sec=3.0)
                    self.clear_weight()
                    self.selected_product = None
                    self.lbl_name.text = '---'
                    self.lbl_price_unit.text = '0.00 DA / kg'
                    self.bottom_nav.switch_tab('screen_products')
                else:
                    self.show_alert('Erreur', err_msg or "Vérifiez la connexion ou l'imprimante.")

            Clock.schedule_once(_on_done, 0)

        threading.Thread(target=_worker, daemon=True).start()

    def show_alert(self, title: str, text: str, auto_close_sec: float = 0):
        is_ok = 'succès' in str(title).lower()
        is_info = 'information' in str(title).lower() or 'attention' in str(title).lower()
        if is_ok:
            icon, accent, bg, border = (
                'check-circle-outline',
                (0.04, 0.62, 0.25, 1),
                (0.91, 0.98, 0.93, 1),
                (0.72, 0.89, 0.76, 1),
            )
        elif is_info:
            icon, accent, bg, border = (
                'information-outline',
                (0.09, 0.44, 0.84, 1),
                (0.92, 0.96, 1, 1),
                (0.78, 0.87, 0.97, 1),
            )
        else:
            icon, accent, bg, border = (
                'alert-circle-outline',
                (0.82, 0.12, 0.12, 1),
                (1, 0.94, 0.94, 1),
                (0.94, 0.78, 0.78, 1),
            )
        self._ui_info_dialog(
            title=title,
            message=text,
            button_text='OK',
            icon=icon,
            accent_color=accent,
            soft_bg=bg,
            border_color=border,
            auto_close_sec=auto_close_sec,
        )

# ================= 6. RAPPORT D'ERREURS GLOBAL & POINT D'ENTRÉE =========================


def send_error_to_telegram(error_traceback: str, error_type: str = 'Erreur Système'):
    def _send_worker():
        if 'GITHUB_SECRET' in BOT_TOKEN or 'GITHUB_SECRET' in MASTER_ADMIN_ID:
            return
        try:
            device_id = get_device_id()
            err_type_map = {
                'Console Exception Hook': 'Exception Non Gérée (Console)',
                'App Critical Crash': "Arrêt Critique de l'Application",
                'Crash Application': "Arrêt Critique de l'Application",
            }
            error_type_fr = err_type_map.get(str(error_type), str(error_type))
            time_now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            safe_traceback = str(error_traceback or '').replace('```', "'''")
            if len(safe_traceback) > 3500:
                safe_traceback = '... [TRONQUÉ] ...\n' + safe_traceback[-3500:]
            msg = (
                f"🚨 *RAPPORT D'ERREUR - {APP_NAME}* 🚨\n\n"
                f"🏷 *Version :* `v{APP_VERSION}`\n"
                f"📱 *Appareil :* `{device_id}`\n"
                f"⏰ *Heure :* `{time_now}`\n"
                f"📌 *Type :* {error_type_fr}\n\n"
                f"🛠 *Détails :*\n```python\n{safe_traceback}\n```"
            )
            requests.post(
                f'https://api.telegram.org/bot{BOT_TOKEN}/sendMessage',
                json={'chat_id': MASTER_ADMIN_ID, 'text': msg, 'parse_mode': 'Markdown'},
                timeout=10,
            )
        except Exception:
            pass

    threading.Thread(target=_send_worker, daemon=True).start()


def console_excepthook(exc_type, exc_value, exc_tb):
    traceback.print_exception(exc_type, exc_value, exc_tb)
    error_msg = ''.join(traceback.format_exception(exc_type, exc_value, exc_tb))
    log_crash(error_msg, 'CRITICAL')
    send_error_to_telegram(error_msg, error_type='Console Exception Hook')


sys.excepthook = console_excepthook

if __name__ == '__main__':
    try:
        ScaleApp().run()
    except Exception:
        error_msg = traceback.format_exc()
        log_crash(f'CRITICAL ERROR: {error_msg}', 'CRITICAL')
        send_error_to_telegram(error_msg, error_type='App Critical Crash')
        try:
            from jnius import autoclass
            PythonActivity = autoclass('org.kivy.android.PythonActivity')
            files_dir = PythonActivity.mActivity.getExternalFilesDir(None).getAbsolutePath()
            with open(os.path.join(files_dir, os.path.basename(CRASH_LOG_FILE)), 'a', encoding='utf-8') as f:
                f.write(f'\n[{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}] [CRITICAL]\n{error_msg}\n')
        except Exception:
            pass
