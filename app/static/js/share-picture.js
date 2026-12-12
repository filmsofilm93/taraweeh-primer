/* The share picture's button (reader/_share_picture.html).
 *
 * Without scripts the card has a plain link that opens the picture. Here the
 * link gives way to a button: it fetches the PNG, then hands it to the
 * phone's own share sheet (navigator.share with files, where canShare says
 * yes), with the night's link in the text so WhatsApp gets both. A browser
 * that cannot share files saves the picture instead. A cancelled share says
 * nothing; a share the browser refuses leaves the picture ready for another
 * press. The picture is fetched once the button comes into view, so the
 * share sheet can open straight from the press.
 */
(function () {
  'use strict';

  var box = document.querySelector('[data-share-picture]');
  if (!box || !window.fetch || !window.Blob || !window.URL || !URL.createObjectURL) return;
  var link = box.querySelector('.share-picture-link');
  var button = box.querySelector('[data-share-picture-button]');
  var status = box.querySelector('[data-share-picture-status]');
  if (!link || !button) return;

  link.hidden = true;
  button.hidden = false;

  var src = box.getAttribute('data-src');
  var name = box.getAttribute('data-file') || 'night.png';
  var pending = null; // the fetch of the picture, started once
  var timer = 0;

  function say(key, stay) {
    if (!status) return;
    var message = key ? (box.getAttribute('data-' + key) || '') : '';
    status.textContent = message;
    window.clearTimeout(timer);
    if (message && !stay) {
      timer = window.setTimeout(function () {
        if (status.textContent === message) status.textContent = '';
      }, 5000);
    }
  }

  function picture() {
    if (!pending) {
      pending = fetch(src, { credentials: 'same-origin' })
        .then(function (response) {
          if (!response.ok) throw new Error('picture ' + response.status);
          return response.blob();
        })
        .then(function (blob) {
          try {
            return new File([blob], name, { type: 'image/png' });
          } catch (err) {
            blob.name = name; // an older browser without the File constructor
            return blob;
          }
        });
      pending.catch(function () { pending = null; }); // a failed fetch is tried again on the next press
    }
    return pending;
  }

  function save(file) {
    var url = URL.createObjectURL(file);
    var a = document.createElement('a');
    a.href = url;
    a.download = name;
    a.rel = 'noopener';
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(function () { URL.revokeObjectURL(url); }, 10000);
    say('saved');
  }

  function canShareFiles(file) {
    try {
      return !!(navigator.share && navigator.canShare && navigator.canShare({ files: [file] }));
    } catch (err) {
      return false;
    }
  }

  // Fetch the picture when the button comes into view (the Share card is the last card).
  if ('IntersectionObserver' in window) {
    var watch = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          picture().catch(function () { /* said on the press, if it fails again */ });
          watch.disconnect();
        }
      });
    });
    watch.observe(button);
  }

  var busy = false;
  button.addEventListener('click', function () {
    if (busy) return;
    busy = true;
    say('making', true);
    picture()
      .then(function (file) {
        if (!canShareFiles(file)) {
          save(file);
          return;
        }
        return navigator.share({
          files: [file],
          title: box.getAttribute('data-title'),
          text: box.getAttribute('data-text')
        }).then(function () {
          say('shared');
        }, function (err) {
          var reason = err && err.name;
          if (reason === 'AbortError') say(''); // the reader closed the share sheet: nothing to say
          else if (reason === 'NotAllowedError') say(''); // the press went stale while fetching: the next one shares at once
          else save(file);
        });
      })
      .catch(function () {
        say('failed');
      })
      .then(function () { busy = false; });
  });
})();
