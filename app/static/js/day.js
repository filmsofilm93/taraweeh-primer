/* Light mode and prayer times (Qasim, 13 Dec 2026).

   Light mode is the sun button itself (templates/_day.html). On, the page is
   sunny by day and turns to the night look by itself at Maghrib, then back at
   sunrise; switched on at night, it is light at once and turns at the next
   Maghrib. Off, it is the night look all day (the app's own look). A line
   under the sun says what it will do next for a few seconds after a tap.

   The prayer times have a button and a panel of their own beside it (Qasim:
   "give it different tabs"); a button marked data-open-times elsewhere on the
   page (the home page's menu) opens the same panel. Light mode needs the same
   times, Maghrib and sunrise, whether or not the panel is ever opened.

   The day's prayer times are worked out here with the adhan library
   (vendor/adhan), for, in this order: the phone's location if the reader gave
   it (kept on this phone only, rounded to about a kilometre), the mosque's
   place on a mosque's page (routes/day.py), or the point of the phone's own
   time zone (/day/zones.json). Nothing about the reader's place is sent.

   Kept in localStorage:
     tp-look         "day" while light mode is on
     tp-look-since   when it was last switched on (ms)
     tp-look-nights  the nights (Maghrib to sunrise, ms) round today, so the
                     first script in base.html can choose the look before
                     anything is drawn
     tp-place        the phone's location, when the reader gave it
     tp-zone-place   the time zone's point, once looked up
     tp-prayer       the method and Asr the reader chose
*/
(function () {
  'use strict';

  var d = document;
  var root = d.documentElement;
  var menus = Array.prototype.slice.call(d.querySelectorAll('[data-day-menu]'));
  var adhan = window.adhan;
  var PRAYERS = ['fajr', 'sunrise', 'dhuhr', 'asr', 'maghrib', 'isha'];
  var DAY = 864e5;

  // -- Storage that never throws ------------------------------------------------

  function get(key) { try { return localStorage.getItem(key); } catch (err) { return null; } }
  function set(key, value) { try { localStorage.setItem(key, value); } catch (err) {} }
  function drop(key) { try { localStorage.removeItem(key); } catch (err) {} }
  function getJSON(key) { try { return JSON.parse(get(key) || 'null'); } catch (err) { return null; } }

  // -- Language and time zone -------------------------------------------------------

  var lang = root.getAttribute('lang') || 'en';
  var locale = { ar: 'ar-u-nu-latn', ur: 'ur-u-nu-latn' }[lang] || 'en';
  var phoneZone = '';
  try { phoneZone = Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (err) {}

  function say(menu, key, values) {
    var text = (menu && menu.getAttribute('data-s-' + key)) || '';
    Object.keys(values || {}).forEach(function (name) { text = text.split('{' + name + '}').join(values[name]); });
    return text;
  }

  var rtl = (root.getAttribute('dir') || '') === 'rtl';

  function clock(date, zone) {
    var text;
    try {
      text = new Intl.DateTimeFormat(locale, { hour: 'numeric', minute: '2-digit', timeZone: zone || undefined }).format(date);
    } catch (err) {
      text = new Intl.DateTimeFormat(locale, { hour: 'numeric', minute: '2-digit' }).format(date);
    }
    // Urdu writes "7:52 AM" in Latin letters: on a right-to-left page it is kept left to right
    // (an isolate), or it would read "AM 7:52". Arabic's "7:52 ص" needs nothing.
    return rtl && /[A-Za-z]/.test(text) ? '\u2066' + text + '\u2069' : text;
  }

  /* The date (year, month, day) it is in a time zone, as a Date at local midnight:
     adhan reads only a date's year, month and day. */
  function dateIn(zone, offsetDays) {
    var parts = { year: 0, month: 0, day: 0 };
    try {
      new Intl.DateTimeFormat('en-US', { timeZone: zone || undefined, year: 'numeric', month: 'numeric', day: 'numeric' })
        .formatToParts(new Date()).forEach(function (p) { if (p.type in parts) parts[p.type] = +p.value; });
    } catch (err) {
      var now = new Date();
      parts = { year: now.getFullYear(), month: now.getMonth() + 1, day: now.getDate() };
    }
    return new Date(parts.year, parts.month - 1, parts.day + (offsetDays || 0));
  }

  // -- The place --------------------------------------------------------------------

  var pagePlace = null;
  menus.some(function (menu) {
    var lat = parseFloat(menu.getAttribute('data-lat'));
    var lon = parseFloat(menu.getAttribute('data-lon'));
    if (!isFinite(lat) || !isFinite(lon)) return false;
    pagePlace = {
      lat: lat, lon: lon, tz: menu.getAttribute('data-tz') || phoneZone,
      name: menu.getAttribute('data-place') || '', source: menu.getAttribute('data-source') || 'zone',
      country: menu.getAttribute('data-country') || ''
    };
    return true;
  });
  var zonePlace = null;

  function savedPlace() {
    var p = getJSON('tp-place');
    if (!p || !isFinite(p.lat) || !isFinite(p.lon)) return null;
    return { lat: p.lat, lon: p.lon, tz: p.tz || phoneZone, name: '', source: 'here', country: p.country || '' };
  }

  function place() {
    return savedPlace() || pagePlace || zonePlace;
  }

  /* The phone's time zone's own point, from the cache or the server's list. */
  function findZonePlace(done) {
    var cached = getJSON('tp-zone-place');
    if (cached && cached.tz === phoneZone && isFinite(cached.lat)) {
      zonePlace = cached;
      return done();
    }
    if (!phoneZone || !menus.length || !window.fetch) return done();
    fetch(menus[0].getAttribute('data-zones'), { credentials: 'same-origin' })
      .then(function (r) { return r.ok ? r.json() : {}; })
      .then(function (zones) {
        var point = zones[phoneZone];
        if (point) {
          zonePlace = {
            lat: point[0], lon: point[1], tz: phoneZone, country: point[2] || '', source: 'zone',
            name: phoneZone.split('/').pop().replace(/_/g, ' ')
          };
          set('tp-zone-place', JSON.stringify(zonePlace));
        }
      })
      .catch(function () {})
      .then(done);
  }

  // -- Prayer times ----------------------------------------------------------------

  /* A default method by country, after the adhan library's own notes. The reader
     can change it; these are starting points, not rulings. */
  var BY_COUNTRY = {
    US: 'NorthAmerica', CA: 'NorthAmerica', GB: 'MoonsightingCommittee',
    SA: 'UmmAlQura', AE: 'Dubai', QA: 'Qatar', KW: 'Kuwait', EG: 'Egyptian',
    PK: 'Karachi', IN: 'Karachi', BD: 'Karachi', AF: 'Karachi',
    MY: 'Singapore', SG: 'Singapore', ID: 'Singapore', BN: 'Singapore',
    TR: 'Turkey', IR: 'Tehran'
  };
  var HANAFI = { PK: 1, IN: 1, BD: 1, AF: 1, TR: 1 };

  function choice(p) {
    var chosen = getJSON('tp-prayer') || {};
    var country = (p && p.country) || '';
    var method = chosen.method && adhan && adhan.CalculationMethod[chosen.method] ? chosen.method : (BY_COUNTRY[country] || 'MuslimWorldLeague');
    var asr = chosen.asr === 'hanafi' || chosen.asr === 'standard' ? chosen.asr : (HANAFI[country] ? 'hanafi' : 'standard');
    return { method: method, asr: asr };
  }

  function timesFor(p, offsetDays) {
    if (!adhan || !p) return null;
    try {
      var c = choice(p);
      var coords = new adhan.Coordinates(p.lat, p.lon);
      var params = adhan.CalculationMethod[c.method]();
      params.madhab = c.asr === 'hanafi' ? adhan.Madhab.Hanafi : adhan.Madhab.Shafi;
      params.highLatitudeRule = adhan.HighLatitudeRule.recommended(coords);
      var times = new adhan.PrayerTimes(coords, dateIn(p.tz, offsetDays), params);
      var ok = PRAYERS.every(function (name) { return times[name] instanceof Date && isFinite(times[name].getTime()); });
      return ok ? times : null;
    } catch (err) {
      return null;
    }
  }

  /* The two nights round today: from yesterday's Maghrib to this morning's
     sunrise, and from tonight's Maghrib to tomorrow's sunrise. */
  function nights(p) {
    var y = timesFor(p, -1), t = timesFor(p, 0), m = timesFor(p, 1);
    if (!y || !t || !m) return null;
    return [[+y.maghrib, +t.sunrise], [+t.maghrib, +m.sunrise]];
  }

  // -- The look ------------------------------------------------------------------------

  var current = { nights: null, key: '' };

  function refreshNights() {
    var p = place();
    var key = p ? [p.lat, p.lon, p.tz, JSON.stringify(choice(p)), dateIn(p.tz, 0).toDateString()].join('|') : '';
    if (key === current.key) return;
    current.key = key;
    current.nights = p ? nights(p) : null;
    if (current.nights) set('tp-look-nights', JSON.stringify(current.nights));
  }

  function isOn() { return get('tp-look') === 'day'; }

  /* The night it is now, if light mode should be resting in it. */
  function nightNow() {
    if (!isOn() || !current.nights) return null;
    var now = Date.now(), since = +get('tp-look-since') || 0;
    for (var i = 0; i < current.nights.length; i++) {
      var n = current.nights[i];
      if (now >= n[0] && now < n[1] && since < n[0]) return n;
    }
    return null;
  }

  function motionAllowed() {
    return !(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  }

  var themeColor = d.querySelector('meta[name="theme-color"]');
  var nightColor = themeColor ? themeColor.getAttribute('content') : '#0B1026';

  var turning = null;

  function show(day, gently) {
    var isDay = root.getAttribute('data-look') === 'day';
    if (themeColor) themeColor.setAttribute('content', day ? '#BFDDF3' : nightColor);
    if (day === isDay) return;
    function change() {
      if (day) root.setAttribute('data-look', 'day');
      else root.removeAttribute('data-look');
    }
    if (gently && !turning && d.startViewTransition && motionAllowed() && !d.hidden) {
      root.classList.add('day-turning');
      turning = d.startViewTransition(change);
      var done = function () { root.classList.remove('day-turning'); turning = null; };
      turning.ready.catch(function () {});
      turning.updateCallbackDone.catch(function () {});
      turning.finished.then(done, done);
    } else {
      change();
    }
  }

  function decide(gently) {
    refreshNights();
    show(isOn() && !nightNow(), gently);
    menus.forEach(fill);
  }

  // -- The panel -----------------------------------------------------------------------

  function fill(menu) {
    var p = place();
    var on = isOn();
    var night = nightNow();
    var zone = (p && p.tz) || phoneZone;

    var toggle = menu.querySelector('[data-day-switch]');
    if (toggle) toggle.setAttribute('aria-checked', on ? 'true' : 'false');

    // Today's times, or tomorrow's once Isha has passed.
    var today = timesFor(p, 0);
    var shown = today;
    var tomorrow = false;
    if (today && Date.now() >= +today.isha) {
      shown = timesFor(p, 1) || today;
      tomorrow = shown !== today;
    }
    var title = menu.querySelector('[data-day-title]');
    if (title) title.textContent = say(menu, tomorrow ? 'tomorrow' : 'today');
    var next = null;
    if (shown) {
      PRAYERS.some(function (name) {
        if (name !== 'sunrise' && +shown[name] > Date.now()) { next = name; return true; }
        return false;
      });
    }
    Array.prototype.forEach.call(menu.querySelectorAll('[data-prayer]'), function (row) {
      var name = row.getAttribute('data-prayer');
      var time = row.querySelector('time');
      if (shown) {
        time.textContent = clock(shown[name], zone);
        time.setAttribute('datetime', shown[name].toISOString());
      } else {
        time.textContent = '--:--';
        time.removeAttribute('datetime');
      }
      row.classList.toggle('is-next', name === next);
    });

    // What light mode will do next.
    var state = menu.querySelector('[data-day-state]');
    if (state) {
      var text;
      if (!on) text = say(menu, 'off');
      else if (!current.nights || !today) text = say(menu, 'unknown');
      else if (night) text = say(menu, 'back', { time: clock(new Date(night[1]), zone) });
      else {
        var maghrib = +today.maghrib > Date.now() ? today.maghrib : (timesFor(p, 1) || today).maghrib;
        text = say(menu, 'until', { time: clock(maghrib, zone) });
      }
      if (state.textContent !== text) state.textContent = text;
    }

    // Where the times are for.
    var where = menu.querySelector('[data-day-place]');
    if (where) {
      var line;
      if (!p) line = say(menu, 'none');
      else if (p.source === 'here') line = say(menu, 'here');
      else line = say(menu, p.source === 'city' ? 'city' : 'zone', { place: p.name });
      if (where.textContent !== line) where.textContent = line;
    }
    var forget = menu.querySelector('[data-day-forget]');
    if (forget) forget.hidden = !savedPlace();
    var locate = menu.querySelector('[data-day-locate]');
    if (locate) locate.hidden = !!savedPlace() || !navigator.geolocation;

    var c = choice(p);
    var method = menu.querySelector('[data-day-method]');
    if (method && method.value !== c.method) method.value = c.method;
    var asr = menu.querySelector('[data-day-asr]');
    if (asr && asr.value !== c.asr) asr.value = c.asr;
  }

  function choose(menu, field, value) {
    var chosen = getJSON('tp-prayer') || {};
    var p = place();
    var c = choice(p);
    chosen.method = chosen.method || c.method;
    chosen.asr = chosen.asr || c.asr;
    chosen[field] = value;
    set('tp-prayer', JSON.stringify(chosen));
    decide(false);
  }

  function locate(menu, button) {
    if (!navigator.geolocation) return;
    var where = menu.querySelector('[data-day-place]');
    if (where) where.textContent = say(menu, 'locating');
    button.disabled = true;
    navigator.geolocation.getCurrentPosition(function (position) {
      button.disabled = false;
      var round = function (x) { return Math.round(x * 100) / 100; };
      var country = (zonePlace && zonePlace.tz === phoneZone && zonePlace.country) || (pagePlace && pagePlace.country) || '';
      set('tp-place', JSON.stringify({ lat: round(position.coords.latitude), lon: round(position.coords.longitude), tz: phoneZone, country: country }));
      decide(false);
      var focus = menu.querySelector('[data-day-forget]');
      if (focus && !focus.hidden) focus.focus();
    }, function () {
      button.disabled = false;
      if (where) where.textContent = say(menu, 'failed');
    }, { enableHighAccuracy: false, timeout: 15000, maximumAge: 6 * 36e5 });
  }

  var telling = null;

  /* Shows what light mode will do next, under the sun, for a few seconds. */
  function tell(menu) {
    menu.classList.add('is-telling');
    clearTimeout(telling);
    telling = setTimeout(function () { menu.classList.remove('is-telling'); }, 5000);
  }

  function wire(menu) {
    menu.hidden = false;
    var times = menu.querySelector('[data-prayer-menu]');
    var toggle = menu.querySelector('[data-day-switch]');
    if (toggle) {
      toggle.addEventListener('click', function () {
        if (isOn()) {
          drop('tp-look');
        } else {
          set('tp-look', 'day');
          set('tp-look-since', String(Date.now()));
        }
        if (times) times.open = false;
        decide(true);
        tell(menu);
      });
    }
    var button = menu.querySelector('[data-day-locate]');
    if (button) button.addEventListener('click', function () { locate(menu, button); });
    var forget = menu.querySelector('[data-day-forget]');
    if (forget) {
      forget.addEventListener('click', function () {
        drop('tp-place');
        decide(false);
        if (button && !button.hidden) button.focus();
      });
    }
    var method = menu.querySelector('[data-day-method]');
    if (method) method.addEventListener('change', function () { choose(menu, 'method', method.value); });
    var asr = menu.querySelector('[data-day-asr]');
    if (asr) asr.addEventListener('change', function () { choose(menu, 'asr', asr.value); });

    if (!times) return;
    // The panel closes on Escape and on a tap elsewhere, as the language menu does.
    times.addEventListener('toggle', function () {
      if (times.open) {
        menu.classList.remove('is-telling');
        decide(false);
      }
    });
    menu.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && times.open) {
        times.open = false;
        var summary = times.querySelector('summary');
        if (summary) summary.focus();
      }
    });
    d.addEventListener('click', function (event) {
      if (times.open && !times.contains(event.target) && !(event.target.closest && event.target.closest('[data-open-times]'))) {
        times.open = false;
      }
    });
  }

  /* Elsewhere on the page (the home page's menu): open the prayer times. */
  function wireOpeners() {
    var times = menus.length && menus[0].querySelector('[data-prayer-menu]');
    if (!times) return;
    Array.prototype.forEach.call(d.querySelectorAll('[data-open-times]'), function (opener) {
      var holder = opener.closest ? opener.closest('[data-times-item]') : null;
      if (holder) holder.hidden = false;
      opener.addEventListener('click', function () {
        if (window.scrollTo) window.scrollTo(0, 0);
        times.open = true;
        var summary = times.querySelector('summary');
        if (summary && summary.focus) summary.focus({ preventScroll: true });
      });
    });
  }

  // -- The day sky ---------------------------------------------------------------------

  function bird() {
    return '<span><svg class="day-bird" viewBox="-13 -7 26 14" aria-hidden="true" focusable="false">' +
      '<path class="day-wing day-wing--l" d="M0 0Q-5-6-12-2"/><path class="day-wing day-wing--r" d="M0 0Q5-6 12-2"/></svg></span>';
  }

  function cloud(n) {
    return '<svg class="day-cloud day-cloud--' + n + '" viewBox="0 0 200 84" aria-hidden="true" focusable="false">' +
      '<path class="day-cloud-shade" d="M26 76Q6 76 8 60Q10 46 28 46Q30 26 54 26Q66 8 92 14Q112 2 132 18Q156 12 164 34Q190 34 192 54Q194 76 170 76Z"/>' +
      '<path class="day-cloud-body" d="M28 70Q10 70 12 57Q14 45 30 46Q32 28 55 29Q67 12 92 18Q112 7 130 22Q153 17 160 37Q184 37 186 54Q187 70 168 70Z"/></svg>';
  }

  function gust(n) {
    return '<svg class="day-gust day-gust--' + n + '" viewBox="0 0 220 34" preserveAspectRatio="none" aria-hidden="true" focusable="false">' +
      '<path d="M2 22C40 22 64 8 104 10C138 12 150 26 186 22C200 20 210 14 218 8"/>' +
      '<path d="M30 30C66 30 92 20 126 22C150 24 164 30 190 28" stroke-opacity="0.6"/></svg>';
  }

  function scene() {
    return '<div class="day-scene" aria-hidden="true">' +
      '<i class="day-beam day-beam--1"></i><i class="day-beam day-beam--2"></i>' +
      '<div class="day-sun"><i class="day-sun-rays"></i><i class="day-sun-halo"></i><i class="day-sun-disc"></i></div>' +
      '<i class="day-mote day-mote--1"></i><i class="day-mote day-mote--2"></i><i class="day-mote day-mote--3"></i>' +
      cloud(1) + cloud(2) + cloud(3) +
      '<div class="day-flock day-flock--1">' + bird() + bird() + bird() + bird() + '</div>' +
      '<div class="day-flock day-flock--2">' + bird() + bird() + bird() + '</div>' +
      '<div class="day-lone">' + bird() + '</div>' +
      gust(1) + gust(2) + gust(3) +
      '<i class="day-leaf day-leaf--1"></i><i class="day-leaf day-leaf--2"></i><i class="day-leaf day-leaf--3"></i>' +
      '<svg class="day-dunes" viewBox="0 0 400 100" preserveAspectRatio="none" aria-hidden="true" focusable="false">' +
      '<path class="day-dune-far" d="M0 58C60 40 120 36 190 50C250 62 320 34 400 44V100H0Z"/>' +
      '<path class="day-dune-near" d="M0 78C70 62 140 66 210 76C280 86 340 66 400 70V100H0Z"/></svg>' +
      '</div>';
  }

  Array.prototype.forEach.call(d.querySelectorAll('.sky'), function (sky) {
    if (!sky.querySelector('.day-scene')) sky.insertAdjacentHTML('beforeend', scene());
  });

  // -- Start ---------------------------------------------------------------------------

  menus.forEach(wire);
  wireOpeners();
  decide(false);
  findZonePlace(function () { current.key = ''; decide(false); });

  // Look again every half minute, and whenever the page comes back: a phone's
  // timers sleep with its screen, so a timer alone would miss Maghrib.
  setInterval(function () { if (!d.hidden) decide(true); }, 30000);
  d.addEventListener('visibilitychange', function () { if (!d.hidden) { current.key = ''; decide(false); } });
  window.addEventListener('pageshow', function () { current.key = ''; decide(false); });
})();
