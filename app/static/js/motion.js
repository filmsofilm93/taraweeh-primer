/* Motion: the few moments the stylesheet (css/motion.css) cannot work out alone.

   Plain JavaScript, no library and no build step, loaded on every page by
   base.html. Every page works and looks the same without it: it only names a
   moment with a class, and motion.css decides how that moment moves. Nothing
   here animates, measures anything more than once, or sends anything.

   - The home page's sections below the first screen rise into view as they are
     scrolled to: .will-reveal on each, then .is-revealed once it is on the
     screen. A section already in view when the page opens is left alone, and
     so is How it works, which opens as a sheet (a popover) instead.
   - A status line that has just said something ("Link copied", "Copied") pops
     in: .is-said. A copy button that has just copied gives a little bounce:
     .is-copied.

   With reduced motion set on the device none of this runs, and motion.css
   would not move these classes anyway. */
(function () {
  'use strict';

  var calm = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  if (calm && calm.matches) return;

  function all(selector) {
    return Array.prototype.slice.call(document.querySelectorAll(selector));
  }

  // -- A line that has just said something -------------------------------------

  function replay(node, name) {
    node.classList.remove(name);
    void node.offsetWidth; // the animation starts again from its beginning
    node.classList.add(name);
  }
  function onNewText(node, name, worthIt) {
    new MutationObserver(function () {
      if (worthIt(node)) replay(node, name);
    }).observe(node, { childList: true, characterData: true, subtree: true });
    node.addEventListener('animationend', function (event) {
      if (event.target === node) node.classList.remove(name);
    });
  }
  if ('MutationObserver' in window) {
    all('[data-share-status], .prep-status').forEach(function (line) {
      onNewText(line, 'is-said', function (node) { return node.textContent.trim() !== ''; });
    });
    all('[data-copied]').forEach(function (button) {
      onNewText(button, 'is-copied', function (node) {
        return node.textContent === node.getAttribute('data-copied');
      });
    });
  }

  // -- The home page's sections, as they come into view ------------------------

  var sections = all('.lead-main--home > section:not(.home-hero):not([popover])');
  if (!sections.length || !('IntersectionObserver' in window)) return;
  var fold = window.innerHeight || document.documentElement.clientHeight;
  var watch = new IntersectionObserver(function (entries) {
    entries.forEach(function (entry) {
      if (!entry.isIntersecting) return;
      entry.target.classList.add('is-revealed');
      watch.unobserve(entry.target);
    });
  }, { rootMargin: '0px 0px -6% 0px' });
  sections.forEach(function (section) {
    if (section.getBoundingClientRect().top < fold * 0.9) return;
    section.classList.add('will-reveal');
    watch.observe(section);
  });
})();
