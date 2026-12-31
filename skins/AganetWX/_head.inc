## Shared head, header bar and nav. Caller sets $active; $lbl must be defined.
#encoding UTF-8
## Theme settings, with defaults so a partial [[[Extras]]] still works.
#set $th_mode    = $getVar('Extras.theme.mode', 'light')
#set $th_gtop    = $getVar('Extras.theme.gradient_top', '#FDDA74')
#set $th_gbot    = $getVar('Extras.theme.gradient_bottom', '#FFFDCA')
#set $th_bg      = $getVar('Extras.theme.page_bg', '#FFFDCA')
#set $th_accent  = $getVar('Extras.theme.accent', '#0a5ca8')
#set $th_font    = $getVar('Extras.theme.font', 'Verdana, Geneva, sans-serif')
#set $th_fsize   = $getVar('Extras.theme.base_font_size', '9pt')
#set $th_density = $getVar('Extras.theme.density', 'comfortable')
#set $th_layout  = $getVar('Extras.theme.layout', 'classic')
#set $th_dbg     = $getVar('Extras.theme.dark_bg', '#16202b')
#set $th_dpanel  = $getVar('Extras.theme.dark_panel', '#1f2c3a')
#set $th_dink    = $getVar('Extras.theme.dark_ink', '#e6edf3')
#set $th_dgtop   = $getVar('Extras.theme.dark_gradient_top', '#243447')
#set $th_dgbot   = $getVar('Extras.theme.dark_gradient_bottom', '#1a2531')
## Modern layout uses a neutral gray page bg unless the user set a custom one.
#if $th_layout == 'modern' and $th_bg in ('#FFFDCA', '#fffdca')
#set $th_bg = '#eef1f5'
#end if
<!DOCTYPE html>
<html lang="$lang">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
#set $page_titles = {'yesterday': 'Yesterday', 'week': 'Week', 'month': 'Month', 'year': 'Year', 'lastyear': 'Last Year', 'archive': 'Archive', 'compare': 'History', 'cameras': 'Cameras', 'about': 'About', 'status': 'Status'}
#set $page = $getVar('active', 'current')
#set $page_title = ($gettext($page_titles[$page]) + ' | ' + $station.location) if $page in $page_titles else $station.location
  <title>$page_title</title>
  <meta name="description" content="$station.location: $gettext('Meta description')">
## Link previews for social and messaging apps. og:url, canonical and og:image
## need absolute URLs, so they appear only when Extras.social.url is set.
#set $og_base = $str($getVar('Extras.social.url', '')).strip().rstrip('/')
#set $og_img = $str($getVar('Extras.social.image', '')).strip()
#if $og_img and not $og_img.startswith(('http://', 'https://'))
#set $og_img = ($og_base + '/' + $og_img.lstrip('/')) if $og_base else ''
#end if
  <meta property="og:type" content="website">
  <meta property="og:title" content="$page_title">
  <meta property="og:description" content="$station.location: $gettext('Meta description')">
#if $og_base
#set $og_url = $og_base + '/' + ('' if $page == 'current' else $page + '.html')
  <meta property="og:url" content="$og_url">
  <link rel="canonical" href="$og_url">
#end if
#if $og_img
  <meta property="og:image" content="$og_img">
  <meta name="twitter:card" content="summary_large_image">
#else
  <meta name="twitter:card" content="summary">
#end if
  <link rel="icon" type="image/svg+xml" href="favicon.svg">
  <link rel="icon" href="favicon.ico" sizes="any">
  <link rel="apple-touch-icon" href="apple-touch-icon.png">
  <meta name="theme-color" content="$th_accent">
  <link rel="stylesheet" href="aganetwx.css?v=$getVar('SKIN_VERSION', '')">
## Auto-refresh: reload after the archive interval (+60s buffer) so the page
## follows new data. Extras.auto_refresh: "auto" (default), seconds, or off.
#set $ar = $str($getVar('Extras.auto_refresh', 'auto')).strip().lower()
#if $ar not in ('off', 'false', '0', 'no', '')
#if $ar == 'auto'
#try
#set $ar_secs = $int($current.interval.raw) * 60 + 60
#except
#set $ar_secs = 360
#end try
#else
#set $ar_secs = $int($ar)
#end if
  <script>
    // Auto-reload to follow new data, but stop after ~60 min so a forgotten,
    // idle tab does not reload forever. Elapsed time accrues across auto-reloads
    // (sessionStorage); a manual reload/navigation starts a fresh 60-min budget.
    (function () {
      var interval = $ar_secs * 1000;
      var budget = 3600 * 1000;               // stop auto-reloading after 60 min
      var K = "aganetwx_ar_elapsed", F = "aganetwx_ar_auto";
      var elapsed = 0;
      try {
        if (sessionStorage.getItem(F) === "1") {   // this load was our auto-reload
          elapsed = parseInt(sessionStorage.getItem(K) || "0", 10) || 0;
        } else {
          sessionStorage.setItem(K, "0");           // manual load: reset the budget
        }
        sessionStorage.removeItem(F);
      } catch (e) {}
      if (elapsed + interval <= budget) {
        setTimeout(function () {
          try {
            sessionStorage.setItem(K, String(elapsed + interval));
            sessionStorage.setItem(F, "1");
          } catch (e) {}
          location.reload();
        }, interval);
      }
    })();
  </script>
#end if
  <style>
    :root {
      --m-gradient-top: $th_gtop;
      --m-gradient-bottom: $th_gbot;
      --m-page-bg: $th_bg;
      --m-accent: $th_accent;
      --m-font: $th_font;
      --m-base-size: $th_fsize;
    }
    html[data-theme="dark"] {
      --m-gradient-top: $th_dgtop;
      --m-gradient-bottom: $th_dgbot;
      --m-page-bg: $th_dbg;
      --m-panel-bg: $th_dpanel;
      --m-ink: $th_dink;
    }
  </style>
## ECharts is about 1 MB: skip it on the pages that draw no chart.
#if $page not in ('about', 'archive', 'cameras', 'status')
  <script src="lib/echarts.min.js?v=$getVar('SKIN_VERSION', '')" defer></script>
#end if
#if $getVar('i18n_enabled', False)
## The page is server-rendered in $lang. The other languages' strings live in
## i18n.js, shared and cached across pages, for the client-side switcher.
  <script>window.AGANETWX_LANG = "$lang";</script>
  <script src="i18n.js?v=$i18n_rev" defer></script>
#end if
  <script>
    // Skin version + optional update check (see initUpdateCheck in aganetwx.js).
    window.AGANETWX_VERSION = "$getVar('SKIN_VERSION', '')";
    window.AGANETWX_UPDATE_CHECK = #echo 'true' if $tf($getVar('Extras.update_check', False)) else 'false'#;
  </script>
  <script>
    // Resolve the active theme before paint to avoid a flash. A visitor's saved
    // preset (localStorage) wins over the configured default. Presets map to a
    // color mode (data-theme) and a layout; the layout class is applied to
    // <body> as soon as it parses (see the inline script right after <body>).
    (function(){
      var PRESETS = {
        modern:  { mode: "light", layout: "modern"  },
        classic: { mode: "light", layout: "classic" },
        dark:    { mode: "dark",  layout: "modern"  }
      };
      var def = "$th_layout" === "classic" ? "classic" : ("$th_mode" === "dark" ? "dark" : "modern");
      var choice = null;
      try { choice = localStorage.getItem("aganetwx_theme"); } catch (e) {}
      if (!choice || !PRESETS[choice]) choice = def;
      var m = PRESETS[choice].mode;
      if ("$th_mode" === "auto" && choice === def && def !== "dark") {
        m = (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) ? "dark" : "light";
      }
      var d = document.documentElement;
      d.setAttribute("data-theme", m);
      d.setAttribute("data-preset", choice);
      d.setAttribute("data-layout", PRESETS[choice].layout);
    })();
  </script>
## Site-wide analytics / verification snippet, injected verbatim. See
## Extras.analytics in skin.conf.
#set $an_head = $str($getVar('Extras.analytics.head', '')).strip()
#if $an_head != ''
$an_head
#end if
</head>
<body class="lang-$lang density-$th_density layout-$th_layout" data-lang="$lang">
  <script>
    // Sync the layout class from the resolved preset (set in <head>) before paint.
    (function(){
      var lay = document.documentElement.getAttribute("data-layout");
      if (lay) { document.body.classList.remove("layout-modern", "layout-classic");
                 document.body.classList.add("layout-" + lay); }
    })();
  </script>

  <header class="header">
    <div class="gradient boxshadow">
      <div class="header_contents">
        <div class="header_top">
          <div>
            <h1 class="station_name">$station.location</h1>
            ## Sub-line under the station name. header_subtitle_show turns it on
            ## or off. When on, header_subtitle sets the text; empty uses the
            ## station hardware (e.g. "Davis Vantage Pro2"), then a generic line.
            #if $tf($getVar('Extras.header_subtitle_show', False))
            #set $hsub = $str($getVar('Extras.header_subtitle', '')).strip()
            #if $hsub
            <div class="station_sub">$hsub</div>
            #elif $getVar('station.hardware', '')
            <div class="station_sub">$station.hardware</div>
            #else
            <div class="station_sub"><span class="i18n" data-i18n="Weather Station">$gettext("Weather Station")</span></div>
            #end if
            #end if
          </div>
          <div class="header_meta">
#if $tf($getVar('Extras.theme.switcher', True))
            <div class="theme-switch"><label for="theme-select" class="switch-lbl">$lbl('Theme'):</label>
              <select id="theme-select">
                <option class="i18n" data-i18n="Modern" value="modern">$gettext('Modern')</option>
                <option class="i18n" data-i18n="Classic" value="classic">$gettext('Classic')</option>
                <option class="i18n" data-i18n="Dark" value="dark">$gettext('Dark')</option>
              </select>
            </div>
#end if
#if $getVar('i18n_enabled', False)
            <div class="lang-switch"><label for="lang-select" class="switch-lbl">$lbl('Language label'):</label>
              <select id="lang-select">
#for $l in $i18n_langs
                <option value="$l.code">$l.name</option>
#end for
              </select>
            </div>
#end if
          </div>
        </div>
      </div>
    </div>
  </header>

## Main webcam banner (aligned to content width), on the Current page. This is
## the original single camera: the flat [[webcam]] url/title/etc. Additional
## cameras (nested sub-sections) appear on the dedicated Cameras page instead.
#set $wc = $getVar('Extras.webcam', {})
#if $getVar('show_current', False) and $wc and $tf($wc.get('enable', False)) and $wc.get('url')
  #set $wc_refresh = int($wc.get('refresh', 0)) if $tf($wc.get('auto_refresh', True)) else 0
  #set $wc_align = str($wc.get('align', 'center')).lower()
  #if $wc_align not in ('left', 'right', 'center')
  #set $wc_align = 'center'
  #end if
  #set $wc_style = ''
  #if $wc.get('max_width')#
  #set $wc_style = $wc_style + 'max-width:' + str(int($wc.get('max_width'))) + 'px;'
  #end if
  #if $wc.get('height')#
  #set $wc_style = $wc_style + 'max-height:' + str(int($wc.get('height'))) + 'px;'
  #end if
  #set $wc_zoom = not $wc.get('link')
  #set $wc_url = $wc.get('url')
  #set $wc_sep = '&' if '?' in $wc_url else '?'
  <div class="webcam-wrap wc-$wc_align">
    <div class="webcam-box"#if $wc_style# style="$wc_style"#end if#>
      #if $wc.get('link')#<a href="$wc.get('link')" target="_blank" rel="noopener">#end if#
      <img id="webcam-img" class="webcam-img#if $wc_zoom# webcam-zoomable#end if#" src="${wc_url}${wc_sep}_t=$current.dateTime.raw" alt="$wc.get('title', 'Webcam')"
           data-src="$wc_url" data-refresh="$wc_refresh"#if $wc_zoom# tabindex="0" role="button"#end if#>
      #if $wc.get('link')#</a>#end if#
      #if $wc_refresh > 0
      <div class="webcam-live"><span class="webcam-dot"></span>$lbl('Refreshing in') <span class="webcam-count">$wc_refresh</span>$lbl('s (short for seconds)')</div>
      #end if
      #if $wc.get('title')#<div class="webcam-cap">$wc.get('title')</div>#end if#
    </div>
  </div>
  #if $wc_zoom
  <div id="webcam-lightbox" class="webcam-lightbox" hidden>
    <button type="button" class="webcam-lightbox-close" aria-label="Close">&times;</button>
    <img class="webcam-lightbox-img" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7" alt="$wc.get('title', 'Webcam')">
  </div>
  #end if
#end if

#include "_nav.inc"
