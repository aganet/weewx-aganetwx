"""Search List Extension: discovers the station's extra observation types and
groups them for the template as $extra_groups (no hardcoded sensor list), and
loads the [Texts] of each configured language for the in-page switcher ($i18n)."""

import json
import os
import time
import zlib

import configobj

import weewx.almanac
import weewx.units
from weewx.cheetahgenerator import SearchList
from weewx.tags import ObservationBinder

# WeeWX assigns no unit group to the numbered battery/signal fields, so they
# format with the %f fallback and a battery reads "0.000000". They are plain
# integers: file them under group_count so the "count" format (%d) applies.
for _n in range(1, 9):
    weewx.units.obs_group_dict.setdefault('batteryStatus%d' % _n, 'group_count')
    weewx.units.obs_group_dict.setdefault('signal%d' % _n, 'group_count')



# Types shown by the main/hi-low panels; skipped here.
CORE = {
    'outTemp', 'inTemp', 'outHumidity', 'inHumidity', 'dewpoint', 'windchill',
    'heatindex', 'appTemp', 'barometer', 'pressure', 'altimeter',
    'windSpeed', 'windGust', 'windDir', 'windGustDir', 'rain', 'rainRate',
    'ET', 'UV', 'radiation', 'cloudbase', 'dateTime', 'usUnits', 'interval',
    'windrun', 'rainfall', 'maxSolarRad',
}

# Map an obs name to a group. First match wins.
def _bucket(key):
    k = key.lower()
    if k.startswith('extratemp') or k.startswith('soiltemp'):
        return 'temp'
    if k.startswith('extrahumid'):
        return 'humidity'
    if k.startswith('soilmoist') or k.startswith('soil'):
        return 'soil'
    if k.startswith('leafwet') or k.startswith('leaftemp') or k.startswith('leaf'):
        return 'leaf'
    if 'battery' in k or k.endswith('_batt') or 'voltage' in k or k.startswith('supplyvolt') \
            or k.startswith('consbattery') or 'signal' in k or 'rssi' in k \
            or k in ('rxcheckpercent', 'snr', 'linkquality'):
        return 'status'
    if k.startswith('pm') or k.startswith('aqi') or k.startswith('co2') \
            or k in ('co', 'nh3', 'no2', 'o3', 'so2', 'pb'):
        return 'air'
    if 'lightning' in k:
        return 'lightning'
    return 'other'


# Numbered sensor families WeeWX ships no [Labels][[Generic]] entry for, so
# $obs.label falls back to the raw key ("batteryStatus1"). Maps the family to a
# [Texts] key; the trailing number is appended. Davis/WLL report batteryStatus1
# per transmitter, Ecowitt-style stations fill extraTempN / soilMoistN etc.
NUMBERED = {
    'apptemp': 'Apparent Temperature',
    'dewpoint': 'Dewpoint',
    'heatindex': 'Heat Index',
    'humidex': 'Humidex',
    'batterystatus': 'Transmitter Battery',
    'signal': 'Signal',
    'extratemp': 'Extra Temperature',
    'extrahumid': 'Extra Humidity',
    'soiltemp': 'Soil Temperature',
    'soilmoist': 'Soil Moisture',
    'leaftemp': 'Leaf Temperature',
    'leafwet': 'Leaf Wetness',
}


# Single (non-numbered) types WeeWX also ships no label for. Same [Texts]
# treatment: air quality, lightning detail, snow, and the battery fields
# weewx/defaults.py happens to omit.
UNLABELLED = {
    'humidex': 'Humidex',
    'inDewpoint': 'Inside Dewpoint', 'heatingTemp': 'Heating Temperature',
    'illuminance': 'Illuminance', 'luminosity': 'Luminosity',
    'noise': 'Noise', 'forecast': 'Forecast',
    'co': 'CO', 'co2': 'CO2', 'nh3': 'NH3', 'no2': 'NO2', 'o3': 'O3',
    'so2': 'SO2', 'pb': 'Lead',
    'pm1_0': 'PM1.0', 'pm2_5': 'PM2.5', 'pm10_0': 'PM10',
    'lightning_energy': 'Lightning Energy',
    'lightning_noise_count': 'Lightning Noise Count',
    'lightning_disturber_count': 'Lightning Disturber Count',
    'snow': 'Snow', 'snowRate': 'Snow Rate', 'snowDepth': 'Snow Depth',
    'snowMoisture': 'Snow Moisture',
    'hail': 'Hail', 'hailRate': 'Hail Rate',
    'hailBatteryStatus': 'Hail Battery', 'snowBatteryStatus': 'Snow Battery',
    'uvBatteryStatus': 'UV Battery',
    'snr': 'Signal to Noise', 'linkQuality': 'Link Quality',
}


def _numbered(key):
    """Split 'batteryStatus1' into ('Transmitter Battery', '1'), else None."""
    i = len(key)
    while i > 0 and key[i - 1].isdigit():
        i -= 1
    if i == len(key) or i == 0:
        return None
    base = NUMBERED.get(key[:i].lower())
    return (base, key[i:]) if base else None


# Display order and heading text (a [Texts] key).
GROUP_ORDER = [
    ('temp',      'Extra Temperatures'),
    ('humidity',  'Extra Humidity'),
    ('soil',      'Soil'),
    ('leaf',      'Leaf'),
    ('air',       'Air Quality'),
    ('lightning', 'Lightning'),
    ('other',     'Other Sensors'),
    ('status',    'Sensor Status'),
]


class AganetWXExtras(SearchList):
    def get_extension_list(self, timespan, db_lookup):
        db_manager = db_lookup()

        try:
            sqlkeys = db_manager.sqlkeys
        except Exception:
            sqlkeys = []

        try:
            record = db_manager.getRecord(timespan.stop)
        except Exception:
            record = None

        # Which types this station actually has. The newest record alone is not
        # enough: an air-quality sensor may report AQI on a slower cycle than
        # the archive interval, and a lightning detector writes nothing between
        # strikes, so both are null in any given record and would look absent.
        # Take the newest record, then fill in from a window of recent history.
        present = {}
        if record:
            for k, v in record.items():
                if v is not None:
                    present[k] = v
        for k in self._recent_keys(db_manager, timespan.stop, sqlkeys):
            present.setdefault(k, None)
        if not present:
            for k in sqlkeys:
                present[k] = None

        # Bucket the non-core types.
        buckets = {}
        for key in sorted(present.keys()):
            if key in CORE:
                continue
            grp = _bucket(key)
            buckets.setdefault(grp, []).append(key)

        # Optional Extras.extra_sensor_groups: a list of group keys to show, in
        # the given order. Empty/unset shows all groups in the default order.
        extras = self.generator.skin_dict.get('Extras', {})
        wanted = extras.get('extra_sensor_groups', '')
        if isinstance(wanted, str):
            wanted = [g.strip() for g in wanted.replace(',', ' ').split()]
        wanted = [g for g in wanted if g]
        if wanted:
            order = [(g, dict(GROUP_ORDER).get(g, g)) for g in wanted]
        else:
            order = GROUP_ORDER

        # Wrap each kept type's latest value as a formattable ValueHelper.
        groups = []
        for grp_key, title in order:
            keys = buckets.get(grp_key, [])
            if not keys:
                continue
            obs = []
            for key in keys:
                binder = ObservationBinder(
                    key, timespan, db_lookup, None, 'current',
                    self.generator.formatter, self.generator.converter)
                vh = binder.last
                if not vh.has_data:
                    continue
                # WeeWX labels the legacy battery/sensor fields but not the
                # numbered ones, where $obs.label returns the key itself.
                label = None
                if self._label_of(key) == key:
                    if key in UNLABELLED:
                        label = self._text(UNLABELLED[key])
                    else:
                        parts = _numbered(key)
                        if parts:
                            label = '%s %s' % (self._text(parts[0]), parts[1])
                obs.append({'key': key, 'value': vh, 'label': label})
            if obs:
                groups.append({'group': grp_key, 'title_key': title, 'obs': obs})

        # When did it last rain? Newest archive record with rain > 0.
        last_rain = self._last_rain(db_manager, timespan.stop)

        # Daylight length and the day-over-day change, both as "10h 58m" /
        # "-2m 18s" strings; the raw almanac values are seconds.
        daylight, daylight_change = self._daylight()

        # Optional custom temperature-chart series.
        series, labels = self._temp_chart(extras)

        # Extra cameras (nested sub-sections) for the Cameras page. The main
        # camera stays the flat [[webcam]] config, rendered as-is on Current.
        extra_webcams, webcam_columns = self._webcams(extras)

        return [{'extra_groups': groups, 'has_extra_sensors': len(groups) > 0,
                 'last_rain': last_rain,
                 'daylight': daylight, 'daylight_change': daylight_change,
                 'temp_chart_series': series, 'temp_chart_labels': labels,
                 'extra_webcams': extra_webcams, 'webcam_columns': webcam_columns}]

    def _webcams(self, extras):
        """Cameras for the dedicated Cameras page, from a SEPARATE
        [[cameras_page]] config block (independent of [[webcam]], which stays
        the single main camera on the Current page). Each [[[name]]] sub-section
        is a camera and inherits the block's shared defaults (refresh,
        auto_refresh, height, max_width, align) unless it overrides them. The
        page is shown only when [[cameras_page]] is enabled and has cameras.
        Returns (cams, columns)."""
        cp = extras.get('cameras_page', {})
        if not hasattr(cp, 'get'):
            return [], 0
        enabled = str(cp.get('enable', 'false')).strip().lower() \
            not in ('false', '0', 'no', 'off', '')
        if not enabled:
            return [], 0
        try:
            columns = int(cp.get('columns', 0) or 0)
        except (TypeError, ValueError):
            columns = 0
        columns = max(0, min(columns, 6))

        def _bool(v, dflt=True):
            return str(v).strip().lower() not in ('false', '0', 'no', 'off', '') \
                if v is not None else dflt

        shared = {
            'auto_refresh': cp.get('auto_refresh', True),
            'refresh': cp.get('refresh', 30),
            'height': cp.get('height', ''),
            'max_width': cp.get('max_width', ''),
            'align': cp.get('align', 'center'),
        }
        subs = [(k, v) for k, v in cp.items() if hasattr(v, 'get')]

        def _one(cfg, fallback_title=''):
            url = cfg.get('url', '')
            if not url:
                return None
            refresh = int(cfg.get('refresh', shared['refresh']) or 0) \
                if _bool(cfg.get('auto_refresh', shared['auto_refresh'])) else 0
            return {
                'url': url,
                'title': cfg.get('title', fallback_title) or '',
                'link': cfg.get('link', '') or '',
                'refresh': refresh,
                'height': cfg.get('height', shared['height']) or '',
                'max_width': cfg.get('max_width', shared['max_width']) or '',
                'align': str(cfg.get('align', shared['align'])).strip().lower(),
            }

        cams = []
        for name, sub in subs:
            cam = _one(sub, name)
            if cam:
                cams.append(cam)
        return cams, columns

    # Built-in temperature series the temp chart already knows.
    _TEMP_BUILTIN = ('outTemp', 'dewpoint', 'appTemp', 'heatindex', 'windchill')

    def _temp_chart(self, extras):
        """Resolve Extras.temp_chart_series into an ordered list of observation
        names plus a label map for the extra (non-built-in) ones. Empty list
        means the chart uses its default series."""
        raw = extras.get('temp_chart_series', '')
        if hasattr(raw, 'split'):
            raw = raw.replace(',', ' ').split()
        names = [str(n).strip() for n in raw if str(n).strip()]
        labels = {}
        for name in names:
            if name not in self._TEMP_BUILTIN:
                labels[name] = self._obs_label(name)
        return names, labels

    def _obs_label(self, obs):
        """Display label for an observation, from the skin's label dict."""
        try:
            labels = self.generator.skin_dict.get('Labels', {}).get('Generic', {})
            return labels.get(obs, obs)
        except Exception:
            return obs

    @staticmethod
    def _hm(secs, sign=False):
        """Seconds as '10h 58m', or '2m 18s' when under an hour."""
        s = int(round(abs(secs)))
        pre = '' if not sign else ('+' if secs >= 0 else '-')
        if s >= 3600:
            return '%s%dh %dm' % (pre, s // 3600, (s % 3600) // 60)
        return '%s%dm %ds' % (pre, s // 60, s % 60)

    def _daylight(self):
        """Length of today's daylight, and the change from yesterday."""
        try:
            stn = self.generator.stn_info
            alm = weewx.almanac.Almanac(
                time.time(), stn.latitude_f, stn.longitude_f,
                altitude=weewx.units.convert(stn.altitude_vt, 'meter')[0])
            visible = alm.sun.visible.raw
            change = alm.sun.visible_change().raw
        except Exception:
            return None, None
        if visible is None:
            return None, None
        return self._hm(visible), (None if change is None
                                   else self._hm(change, sign=True))

    def _recent_keys(self, db_manager, now_ts, sqlkeys, days=7):
        """Schema columns that hold at least one value in the recent window.

        One MAX() pass over the window: a column that is NULL in every row of
        it has no sensor behind it, while one with any value does.
        """
        cols = [k for k in sqlkeys if k not in CORE]
        if not cols:
            return []
        extras = self.generator.skin_dict.get('Extras', {})
        try:
            days = int(extras.get('extra_sensor_days', days))
        except Exception:
            pass
        sql = 'SELECT %s FROM archive WHERE dateTime > ?' % ', '.join(
            'MAX("%s")' % c for c in cols)
        try:
            row = next(db_manager.genSql(sql, (now_ts - days * 86400,)))
        except Exception:
            return []
        return [c for c, v in zip(cols, row) if v is not None]

    def _label_of(self, key):
        """What $obs.label would render for this key."""
        labels = self.generator.skin_dict.get('Labels', {}).get('Generic', {})
        return labels.get(key, key)

    def _text(self, key):
        """A [Texts] string for the active language, falling back to the key."""
        texts = self.generator.skin_dict.get('Texts', {})
        return texts.get(key, key)

    def _last_rain(self, db_manager, now_ts):
        """ValueHelper for the timestamp of the last rain, plus an 'ago' string.
        Returns None if the archive has no rain or the query fails."""
        try:
            row = db_manager.getSql(
                "SELECT MAX(dateTime) FROM %s WHERE rain > 0"
                % db_manager.table_name)
        except Exception:
            return None
        if not row or row[0] is None:
            return None
        ts = int(row[0])
        vt = weewx.units.ValueTuple(ts, 'unix_epoch', 'group_time')
        vh = weewx.units.ValueHelper(vt, 'current',
                                     self.generator.formatter,
                                     self.generator.converter)
        days = int((int(now_ts) - ts) // 86400)
        return {'time': vh, 'days': days}


class AganetWXI18n(SearchList):
    """Loads the [Texts] of every language in Extras.languages and exposes them
    as $i18n_json (a JSON map code -> {key: text}) plus $i18n_langs (ordered
    list of {code, name}). Powers the client-side language switcher: one build
    carries all languages, no per-language duplication of the site."""

    def __init__(self, generator):
        SearchList.__init__(self, generator)
        extras = generator.skin_dict.get('Extras', {})
        codes = extras.get('languages', '')
        if isinstance(codes, str):
            codes = [c.strip() for c in codes.replace(',', ' ').split()]
        skin_dir = self._skin_dir(generator)
        self.dicts, self.names = {}, []
        for code in [c for c in codes if c]:
            texts, name = self._load(skin_dir, code)
            if texts is None:
                continue
            self.dicts[code] = texts
            self.names.append({'code': code, 'name': name or code})

    @staticmethod
    def _skin_dir(generator):
        sd = generator.skin_dict
        root = sd.get('SKIN_ROOT', '')
        name = sd.get('skin', sd.get('SKIN_NAME', ''))
        weewx_root = generator.config_dict.get('WEEWX_ROOT', '')
        if root and not os.path.isabs(root):
            root = os.path.join(weewx_root, root)
        return os.path.join(root, name)

    @staticmethod
    def _load(skin_dir, code):
        path = os.path.join(skin_dir, 'lang', '%s.conf' % code)
        if not os.path.exists(path):
            return None, None
        try:
            cfg = configobj.ConfigObj(path, encoding='utf-8')
        except Exception:
            return None, None
        texts = dict(cfg.get('Texts', {}))
        # Fold in observation names so chart/label keys resolve too.
        for k, v in dict(cfg.get('Labels', {}).get('Generic', {})).items():
            texts.setdefault(k, v)
        return texts, texts.get('Language')

    def get_extension_list(self, timespan, db_lookup):
        i18n_json = json.dumps(self.dicts, ensure_ascii=True)
        return [{
            'i18n_json': i18n_json,
            # Cache-buster for i18n.js: changes when any translation does.
            'i18n_rev': '%08x' % zlib.crc32(i18n_json.encode('ascii')),
            'i18n_langs': self.names,
            'i18n_enabled': len(self.names) > 1,
        }]


class AganetWXSolar(SearchList):
    """Fetches HamQSL (N0NBH) solar-terrestrial data and exposes it to the
    template as $solar. Self-contained: only the server makes the request, so
    the generated page has no client-side external calls.

    The reading is cached on disk with its fetch time. A network fetch happens
    only when the cache is missing or older than solar_refresh (default 3600s);
    every other report cycle reads the cache and adds no delay. HamQSL itself
    updates roughly hourly, so an hour is a sensible default. A failed fetch
    falls back to the cached reading; the card stays hidden only until the first
    successful fetch."""

    URL = 'https://www.hamqsl.com/solarxml.php'

    def get_extension_list(self, timespan, db_lookup):
        extras = self.generator.skin_dict.get('Extras', {})
        enabled = str(extras.get('solar', 'false')).strip().lower() \
            not in ('false', '0', 'no', 'off', '')
        if not enabled:
            return [{'solar': None}]
        try:
            timeout = int(extras.get('solar_timeout', 15))
        except (TypeError, ValueError):
            timeout = 15
        try:
            refresh = int(extras.get('solar_refresh', 3600))
        except (TypeError, ValueError):
            refresh = 3600

        import time
        cache_path = self._cache_path()
        cached, age = self._read_cache(cache_path)
        # Serve from cache unless it is missing or stale.
        if cached is not None and age is not None and age < refresh:
            return [{'solar': cached}]

        data = self._fetch(timeout)
        if data is not None:
            self._write_cache(cache_path, data, time.time())
            return [{'solar': data}]
        # Fetch failed: reuse the last good reading if we have one.
        return [{'solar': cached}]

    def _cache_path(self):
        import tempfile
        return os.path.join(tempfile.gettempdir(), 'aganetwx_solar.json')

    def _read_cache(self, path):
        import time
        try:
            with open(path, 'r', encoding='utf-8') as f:
                obj = json.load(f)
            return obj.get('data'), time.time() - float(obj.get('fetched', 0))
        except Exception:
            return None, None

    def _write_cache(self, path, data, fetched):
        try:
            tmp = path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump({'fetched': fetched, 'data': data}, f)
            os.replace(tmp, path)
        except Exception:
            pass

    def _fetch(self, timeout):
        import urllib.request
        import xml.etree.ElementTree as ET
        try:
            with urllib.request.urlopen(self.URL, timeout=timeout) as resp:
                raw = resp.read()
            root = ET.fromstring(raw)
            sd = root.find('solardata')
            if sd is None:
                return None

            def txt(tag):
                el = sd.find(tag)
                return el.text.strip() if el is not None and el.text else ''

            bands = {}
            cc = sd.find('calculatedconditions')
            if cc is not None:
                for band in cc.findall('band'):
                    name = band.get('name')
                    time = band.get('time')
                    if name and time and band.text:
                        bands.setdefault(name, {})[time] = band.text.strip()

            return {
                'updated': txt('updated'),
                'sfi': txt('solarflux'),
                'sunspots': txt('sunspots'),
                'aindex': txt('aindex'),
                'kindex': txt('kindex'),
                'xray': txt('xray'),
                'geomag': txt('geomagfield'),
                # Ordered list of (band-label, day-condition, night-condition).
                'bands': [(n, bands[n].get('day', ''), bands[n].get('night', ''))
                          for n in ('80m-40m', '30m-20m', '17m-15m', '12m-10m')
                          if n in bands],
            }
        except Exception:
            return None


class AganetWXCompare(SearchList):
    """Compares today with the recent past using the station's own archive,
    exposed as $compare on the Current page. All comparisons use only local
    data. None of the fields are shown unless there is enough history for them.

    Fields (each may be None):
      temp_vs_yesterday : {'delta': ValueHelper, 'warmer': bool}
          Today's highest temperature so far vs yesterday up to the SAME time of
          day (a fair like-for-like comparison, not today-so-far vs a full day).
      month_rain        : {'pct': int, 'more': bool, 'month_name_key': str,
                           'years': int}
          This month's rain total vs the average of the same month in prior
          years (needs at least two prior years). Percentage difference.
      lastyear_hi       : ValueHelper
          The highest temperature on this calendar date one year ago, as a plain
          factual data point (a single day is weather, not climate, so it is not
          phrased as a trend).

    Off unless Extras.compare is set."""

    MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July',
              'August', 'September', 'October', 'November', 'December']

    def get_extension_list(self, timespan, db_lookup):
        extras = self.generator.skin_dict.get('Extras', {})
        enabled = str(extras.get('compare', 'false')).strip().lower() \
            not in ('false', '0', 'no', 'off', '')
        if not enabled:
            return [{'compare': None}]
        try:
            result = self._compare(db_lookup(), timespan.stop)
        except Exception:
            result = None
        return [{'compare': result}]

    def _temp_vh(self, value):
        if value is None:
            return None
        vt = weewx.units.ValueTuple(float(value), 'degree_C', 'group_temperature')
        return weewx.units.ValueHelper(vt, 'current', self.generator.formatter,
                                       self.generator.converter)

    def _compare(self, db_manager, now_ts):
        import time
        table = db_manager.table_name
        now_ts = int(now_ts)
        lt = time.localtime(now_ts)
        secs_into_day = lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec
        day_start = now_ts - secs_into_day

        def temp_c(value, usUnits):
            """outTemp to degC (US stores degF)."""
            if value is None:
                return None
            return (value - 32.0) * 5.0 / 9.0 if usUnits == 1 else value

        # unit system for conversions
        try:
            sysid = db_manager.std_unit_system
        except Exception:
            sysid = 16
        us = (sysid == 1)

        out = {}

        # --- Today's max so far vs yesterday up to the same time of day ---
        row_t = db_manager.getSql(
            "SELECT MAX(outTemp) FROM %s WHERE dateTime > ?" % table, (day_start,))
        row_y = db_manager.getSql(
            "SELECT MAX(outTemp) FROM %s WHERE dateTime > ? AND dateTime <= ?" % table,
            (day_start - 86400, day_start - 86400 + secs_into_day))
        if row_t and row_t[0] is not None and row_y and row_y[0] is not None:
            t_c = temp_c(row_t[0], us)
            y_c = temp_c(row_y[0], us)
            delta_c = t_c - y_c
            if abs(delta_c) >= 0.1:
                out['temp_vs_yesterday'] = {
                    'delta': self._temp_vh(abs(delta_c)),
                    'warmer': delta_c > 0,
                }

        # --- This month so far vs the same month, up to the same day AND time
        # of day, in prior years. Truly like-for-like: Jul 1..18 09:00 this year
        # against Jul 1..18 09:00 of each past year, so today's partial day is
        # matched against prior years' partial days (accurate even on day 1). ---
        mm = time.strftime('%m', lt)
        cur_year = time.strftime('%Y', lt)
        # Cutoff as month-day-time within the year; compare as a string.
        cutoff = time.strftime('%m-%d %H:%M', lt)
        totals = {}
        for yr, tot in db_manager.genSql(
                "SELECT strftime('%%Y', dateTime, 'unixepoch', 'localtime') yr, "
                "SUM(rain) FROM %s WHERE strftime('%%m', dateTime, 'unixepoch', "
                "'localtime') = ? AND strftime('%%m-%%d %%H:%%M', dateTime, "
                "'unixepoch', 'localtime') <= ? GROUP BY yr" % table, (mm, cutoff)):
            if tot is not None:
                totals[yr] = tot
        this_month = totals.get(cur_year)
        prior = [v for y, v in totals.items() if y != cur_year]
        if this_month is not None and len(prior) >= 2:
            avg = sum(prior) / len(prior)
            if avg > 0:
                pct = int(round((this_month - avg) / avg * 100.0))
                if abs(pct) >= 1:
                    out['month_rain'] = {
                        'pct': abs(pct), 'more': pct > 0,
                        'month_name_key': self.MONTHS[int(mm) - 1],
                        'years': len(prior),
                    }

        # --- This month's average temperature so far vs the same month up to
        # the same day in prior years (like-for-like, same as the rain). ---
        avgs = {}
        for yr, avgt in db_manager.genSql(
                "SELECT strftime('%%Y', dateTime, 'unixepoch', 'localtime') yr, "
                "AVG(outTemp) FROM %s WHERE strftime('%%m', dateTime, 'unixepoch', "
                "'localtime') = ? AND strftime('%%m-%%d %%H:%%M', dateTime, "
                "'unixepoch', 'localtime') <= ? GROUP BY yr" % table, (mm, cutoff)):
            if avgt is not None:
                avgs[yr] = temp_c(avgt, us)
        this_avg = avgs.get(cur_year)
        prior_avg = [v for y, v in avgs.items() if y != cur_year]
        if this_avg is not None and len(prior_avg) >= 2:
            mean = sum(prior_avg) / len(prior_avg)
            delta_c = this_avg - mean
            if abs(delta_c) >= 0.1:
                out['month_temp'] = {
                    'delta': self._temp_vh(abs(delta_c)),
                    'warmer': delta_c > 0,
                    'month_name_key': self.MONTHS[int(mm) - 1],
                    'years': len(prior_avg),
                }

        # --- Today's high so far vs the same calendar date last year, up to the
        # same time of day (like-for-like, not today-so-far vs a full past day).
        # A single day year-to-year is weather not climate, but it is a fun
        # data point; phrased as a plain warmer/cooler difference. ---
        ly_date = '%04d-%s' % (int(cur_year) - 1, time.strftime('%m-%d', lt))
        ly_start = None
        row_ls = db_manager.getSql(
            "SELECT MIN(dateTime) FROM %s WHERE "
            "strftime('%%Y-%%m-%%d', dateTime, 'unixepoch', 'localtime') = ?" % table,
            (ly_date,))
        if row_ls and row_ls[0] is not None:
            ly_start = int(row_ls[0]) - 1   # just before that day's first record
        row_ly = None
        if ly_start is not None:
            row_ly = db_manager.getSql(
                "SELECT MAX(outTemp) FROM %s WHERE dateTime > ? AND dateTime <= ?" % table,
                (ly_start, ly_start + secs_into_day))
        if (row_ly and row_ly[0] is not None
                and row_t and row_t[0] is not None):
            ly_c = temp_c(row_ly[0], us)
            today_c = temp_c(row_t[0], us)
            delta_c = today_c - ly_c
            if abs(delta_c) >= 0.1:
                out['vs_lastyear'] = {
                    'delta': self._temp_vh(abs(delta_c)),
                    'warmer': delta_c > 0,
                }

        return out or None


class AganetWXCompareData(SearchList):
    """Builds the dataset for the interactive Compare page: for each metric,
    the value on every day-of-month, grouped by calendar month and year, across
    the whole archive. Lets a visitor overlay, say, July's daily mean
    temperature for every year. Exposed as $compare_data (a JSON string) and
    $compare_years. Only built when Extras.compare_page is on, and only for the
    Compare page (period_key == 'compare'), so it costs nothing elsewhere.

    Shape: {metric: {"07": {"2023": [d1..d31 or null], ...}, ...}, ...}
    Values are in the report's display units (converted from the DB)."""

    # metric key -> (db column, aggregate, unit group)
    METRICS = [
        ('temp',      'outTemp',     'avg', 'group_temperature'),
        ('rain',      'rain',        'sum', 'group_rain'),
        ('wind',      'windSpeed',   'avg', 'group_speed'),
        ('humidity',  'outHumidity', 'avg', 'group_percent'),
        ('pressure',  'barometer',   'avg', 'group_pressure'),
        ('uv',        'UV',          'max', 'group_uv'),
        ('radiation', 'radiation',   'avg', 'group_radiation'),
    ]

    # Held in-process for the report run (the SLE runs for every template).
    _cached = None

    def get_extension_list(self, timespan, db_lookup):
        extras = self.generator.skin_dict.get('Extras', {})
        enabled = str(extras.get('compare_page', 'false')).strip().lower() \
            not in ('false', '0', 'no', 'off', '')
        if not enabled:
            return [{'compare_data': None, 'compare_years': []}]
        if AganetWXCompareData._cached is None:
            AganetWXCompareData._cached = self._load_or_build(extras, db_lookup)
        return [AganetWXCompareData._cached]

    def _load_or_build(self, extras, db_lookup):
        """Aggregating the whole archive is expensive, and the history barely
        changes within a day, so the result is cached on disk and rebuilt only
        when older than compare_refresh seconds (default 86400 = once a day)."""
        try:
            ttl = int(extras.get('compare_refresh', 86400))
        except (TypeError, ValueError):
            ttl = 86400
        path = self._cache_path()
        cached = self._read_cache(path, ttl)
        if cached is not None:
            return cached
        try:
            data, years = self._build(db_lookup())
            result = {
                'compare_data': json.dumps(data, ensure_ascii=True) if data else None,
                'compare_years': years,
            }
        except Exception:
            result = {'compare_data': None, 'compare_years': []}
        self._write_cache(path, result)
        return result

    def _cache_path(self):
        import tempfile
        return os.path.join(tempfile.gettempdir(), 'aganetwx_compare.json')

    def _read_cache(self, path, ttl):
        import time
        try:
            if time.time() - os.path.getmtime(path) >= ttl:
                return None
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return None

    def _write_cache(self, path, result):
        try:
            tmp = path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(result, f)
            os.replace(tmp, path)
        except Exception:
            pass

    def _convert(self, value, group, sysid):
        """Convert a native-unit DB value to the report's display units, rounded
        to the same number of decimals the skin uses elsewhere (from WeeWX's
        [[StringFormats]] for the display unit), so History/records values match
        the rest of the site instead of showing spurious extra decimals."""
        if value is None:
            return None
        # Native unit for this group in the database's unit system.
        unit = weewx.units.std_groups.get(sysid, {}).get(group)
        vt = weewx.units.ValueTuple(float(value), unit, group)
        try:
            out = self.generator.converter.convert(vt)
            return round(out[0], self._decimals(out[1]))
        except Exception:
            return round(float(value), 1)

    def _decimals(self, unit):
        """Decimal places for a display unit, read from the skin's
        [[StringFormats]] (e.g. '%.1f' -> 1). Defaults to 1 if unknown."""
        try:
            fmts = self.generator.skin_dict.get('Units', {}).get('StringFormats', {})
            fmt = fmts.get(unit, '%.1f')
            import re
            m = re.search(r'\.(\d+)f', str(fmt))
            return int(m.group(1)) if m else 1
        except Exception:
            return 1

    def _build(self, db_manager):
        table = db_manager.table_name
        try:
            sysid = db_manager.std_unit_system
        except Exception:
            sysid = 16

        years = set()
        data = {}
        for key, col, agg, group in self.METRICS:
            # Per-day within each month (for the "by month" view).
            month_map = {}
            sql = ("SELECT strftime('%%m', dateTime, 'unixepoch', 'localtime') mo, "
                   "strftime('%%Y', dateTime, 'unixepoch', 'localtime') yr, "
                   "CAST(strftime('%%d', dateTime, 'unixepoch', 'localtime') AS INTEGER) dy, "
                   "%s(%s) FROM %s WHERE %s IS NOT NULL GROUP BY mo, yr, dy"
                   % (agg.upper(), col, table, col))
            for mo, yr, dy, val in db_manager.genSql(sql):
                if val is None or dy is None:
                    continue
                years.add(yr)
                arr = month_map.setdefault(mo, {}).setdefault(yr, [None] * 31)
                if 1 <= dy <= 31:
                    arr[dy - 1] = self._convert(val, group, sysid)
            data[key] = month_map

            # Per-month within each year (for the "whole year" view): rain is a
            # monthly total, everything else a monthly average.
            #
            # The average is taken over DAILY values, not raw records. Averaging
            # records directly weights each day by how many rows it holds, so a
            # spell logged at a shorter archive interval (or a month with an
            # outage) pulls the monthly mean toward the denser days. Rain and
            # the max aggregates are summed/maxed, where that does not apply.
            year_agg = 'SUM' if agg == 'sum' else ('MAX' if agg == 'max' else 'AVG')
            year_map = {}
            if year_agg == 'AVG':
                ysql = ("SELECT yr, mo, AVG(dv) FROM ("
                        "SELECT strftime('%%Y', dateTime, 'unixepoch', 'localtime') yr, "
                        "CAST(strftime('%%m', dateTime, 'unixepoch', 'localtime') AS INTEGER) mo, "
                        "strftime('%%j', dateTime, 'unixepoch', 'localtime') dy, "
                        "AVG(%s) dv FROM %s WHERE %s IS NOT NULL "
                        "GROUP BY yr, mo, dy) GROUP BY yr, mo"
                        % (col, table, col))
            else:
                ysql = ("SELECT strftime('%%Y', dateTime, 'unixepoch', 'localtime') yr, "
                        "CAST(strftime('%%m', dateTime, 'unixepoch', 'localtime') AS INTEGER) mo, "
                        "%s(%s) FROM %s WHERE %s IS NOT NULL GROUP BY yr, mo"
                        % (year_agg, col, table, col))
            for yr, mo, val in db_manager.genSql(ysql):
                if val is None or mo is None:
                    continue
                arr = year_map.setdefault(yr, [None] * 12)
                if 1 <= mo <= 12:
                    arr[mo - 1] = self._convert(val, group, sysid)
            data[key + '_year'] = year_map

        data['records'] = self._monthly_records(db_manager, table, sysid)
        return data, sorted(years)

    def _monthly_records(self, db_manager, table, sysid):
        """All-time records per calendar month, across the whole archive:
        - temp: hottest and coldest day-value, each with the date it happened.
        - rain: wettest monthly total (with its year) and the average monthly
          total. Rain day/wet-day counts are deliberately omitted since sparse
          historic rain data would make them misleading.
        Shape: {'temp': {mo: {hi/hi_ts/lo/lo_ts}}, 'rain': {mo: {max/max_yr/avg}}}."""
        temp = {}
        # Hottest/coldest daily reading and when. MAX/MIN of the raw column with
        # the matching dateTime via a correlated subquery per month is costly;
        # instead scan daily extremes and track the peak per month in Python.
        tsql = ("SELECT CAST(strftime('%%m', dateTime, 'unixepoch', 'localtime') AS INTEGER) mo, "
                "dateTime, outTemp FROM %s WHERE outTemp IS NOT NULL" % table)
        hi = {}
        lo = {}
        for mo, ts, val in db_manager.genSql(tsql):
            if mo is None or val is None:
                continue
            v = float(val)
            if mo not in hi or v > hi[mo][0]:
                hi[mo] = (v, ts)
            if mo not in lo or v < lo[mo][0]:
                lo[mo] = (v, ts)
        for mo in range(1, 13):
            if mo in hi or mo in lo:
                rec = {}
                if mo in hi:
                    rec['hi'] = self._convert(hi[mo][0], 'group_temperature', sysid)
                    rec['hi_ts'] = int(hi[mo][1])
                if mo in lo:
                    rec['lo'] = self._convert(lo[mo][0], 'group_temperature', sysid)
                    rec['lo_ts'] = int(lo[mo][1])
                temp['%02d' % mo] = rec

        # Rain: wettest calendar-month total (which year) and the mean total.
        rain = {}
        rsql = ("SELECT CAST(strftime('%%m', dateTime, 'unixepoch', 'localtime') AS INTEGER) mo, "
                "strftime('%%Y', dateTime, 'unixepoch', 'localtime') yr, "
                "SUM(rain) FROM %s WHERE rain IS NOT NULL GROUP BY mo, yr" % table)
        totals = {}
        for mo, yr, val in db_manager.genSql(rsql):
            if mo is None or val is None:
                continue
            totals.setdefault(mo, []).append((float(val), yr))
        for mo, items in totals.items():
            vals = [v for v, _ in items]
            if not vals:
                continue
            best_val, best_yr = max(items, key=lambda p: p[0])
            rain['%02d' % mo] = {
                'max': self._convert(best_val, 'group_rain', sysid),
                'max_yr': best_yr,
                'avg': self._convert(sum(vals) / len(vals), 'group_rain', sysid),
            }
        return {'temp': temp, 'rain': rain}


class AganetWXStatus(SearchList):
    """Station data health for the Status page, as $status.

    Scope is deliberately the data, not the host: record counts, coverage,
    archive gaps and database size. No OS, Python, disk or load figures, which
    would fingerprint the server on a public page without saying anything about
    whether the station is logging.

    Counting rows and scanning for gaps is wasted work on a station that
    reports every minute, so both are cached for status refresh seconds
    (default 3600) in a module-level cache shared by every page of a run.
    """

    _cache = None
    _cache_time = 0.0

    def get_extension_list(self, timespan, db_lookup):
        extras = self.generator.skin_dict.get('Extras', {})
        conf = extras.get('status', {})
        try:
            refresh = int(conf.get('refresh', 3600))
        except Exception:
            refresh = 3600
        try:
            gap_days = int(conf.get('gap_days', 7))
        except Exception:
            gap_days = 7
        try:
            gap_limit = int(conf.get('gap_limit', 10))
        except Exception:
            gap_limit = 10

        now = time.time()
        if (AganetWXStatus._cache is None
                or now - AganetWXStatus._cache_time > refresh):
            AganetWXStatus._cache = self._gather(db_lookup, gap_days, gap_limit)
            AganetWXStatus._cache_time = now

        status = dict(AganetWXStatus._cache)
        status['generated'] = time.strftime('%Y-%m-%d %H:%M')
        status['refresh_minutes'] = refresh // 60
        return [{'status': status}]

    def _gather(self, db_lookup, gap_days, gap_limit):
        info = {
            'records': None, 'records_human': None,
            'first_record': None, 'last_record': None,
            'interval': None,
            'last_24h': None, 'expected_24h': None, 'coverage': None,
            'size_human': None,
            'gaps': [], 'gap_count': 0, 'gap_days': gap_days,
            'ok': False,
        }
        try:
            dbm = db_lookup()
        except Exception:
            return info

        try:
            row = next(dbm.genSql(
                'SELECT COUNT(*), MIN(dateTime), MAX(dateTime) FROM archive'))
        except Exception:
            return info
        if not row or not row[0]:
            return info

        info['ok'] = True
        info['records'] = row[0]
        info['records_human'] = '{:,}'.format(row[0])
        info['first_record'] = self._stamp(row[1])
        info['last_record'] = self._stamp(row[2])
        last_ts = row[2]

        # Interval from the newest record: what is actually being written,
        # rather than what the config says should be.
        try:
            info['interval'] = next(dbm.genSql(
                'SELECT interval FROM archive ORDER BY dateTime DESC LIMIT 1'))[0]
        except Exception:
            pass

        if last_ts:
            try:
                got = next(dbm.genSql(
                    'SELECT COUNT(*) FROM archive WHERE dateTime > ?',
                    (last_ts - 86400,)))[0]
                info['last_24h'] = got
                if info['interval']:
                    want = int(round(1440.0 / info['interval']))
                    info['expected_24h'] = want
                    if want:
                        info['coverage'] = int(round(got * 100.0 / want))
            except Exception:
                pass

            info['gaps'], info['gap_count'] = self._gaps(
                dbm, last_ts, gap_days, info['interval'], gap_limit)

        info['size_human'] = self._db_size(dbm)
        return info

    def _gaps(self, dbm, last_ts, gap_days, interval, limit):
        """Archive gaps in the window: consecutive records further apart than
        twice the archive interval. Returns (rows, total_count)."""
        if not interval:
            return [], 0
        since = last_ts - gap_days * 86400
        tol = interval * 60 * 2
        rows, prev = [], None
        try:
            for (ts,) in dbm.genSql(
                    'SELECT dateTime FROM archive WHERE dateTime >= ? '
                    'ORDER BY dateTime', (since,)):
                if prev is not None and ts - prev > tol:
                    rows.append({'start': self._stamp(prev, short=True),
                                 'end': self._stamp(ts, short=True),
                                 'minutes': int(round((ts - prev) / 60.0))})
                prev = ts
        except Exception:
            return [], 0
        rows.reverse()
        return rows[:limit], len(rows)

    def _db_size(self, dbm):
        """Database file size, when the backend is a local file (SQLite)."""
        try:
            path = dbm.connection.file_path
        except Exception:
            return None
        try:
            return self._bytes(os.path.getsize(path))
        except Exception:
            return None

    @staticmethod
    def _stamp(ts, short=False):
        if not ts:
            return None
        fmt = '%Y-%m-%d %H:%M' if short else '%Y-%m-%d %H:%M:%S'
        return time.strftime(fmt, time.localtime(ts))

    @staticmethod
    def _bytes(n):
        for unit in ('B', 'KB', 'MB', 'GB'):
            if n < 1024 or unit == 'GB':
                return '%.1f %s' % (n, unit) if unit != 'B' else '%d B' % n
            n /= 1024.0
