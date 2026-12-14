/**
 * @fileoverview Behaviour shared by the site's pages: the preview notice's close button, the
 * header menu on narrow screens, the carousel on the home page, the search on the models page,
 * and on a model page the text tabs, the citation button and the button that opens the viewer's
 * controls on a narrow screen. Every page works without it: the home page carousel is then a row to scroll by hand, the models page is a
 * plain list of all models, and a model page shows its first tab.
 */
(() => {
  'use strict';

  /** How long the citation button reads "Copied", in milliseconds. */
  const COPIED_MS = 1500;
  /** How long the home page carousel rests between moves, in milliseconds. */
  const SLIDE_MS = 3000;
  /** How long the carousel takes to slide on by one card, in milliseconds. */
  const MOVE_MS = 500;

  /**
   * @param {string} id An element id.
   * @return {?HTMLElement} The element, or null if this page has none.
   */
  const $ = (id) => document.getElementById(id);

  /**
   * Runs the close button of a preview copy's notice. Closing is remembered for the browser
   * session, so the notice stays away on the pages visited next.
   */
  const startPreviewNote = () => {
    const button = $('preview-close');
    if (!button) return;
    button.addEventListener('click', () => {
      document.documentElement.classList.add('note-closed');
      try {
        sessionStorage.setItem('preview-note', 'closed');
      } catch (error) {
        // Storage is unavailable in some private windows; the notice is then closed per page.
      }
    });
  };

  /**
   * Runs the header's menu button, which on a narrow screen opens the page links other than
   * "Models". The menu closes on a second press, on Escape, and on a press anywhere outside it.
   */
  const startMenu = () => {
    const button = $('menu-button');
    const nav = $('site-menu');
    if (!button || !nav) return;
    const setOpen = (open) => {
      nav.classList.toggle('open', open);
      button.setAttribute('aria-expanded', String(open));
    };
    button.addEventListener('click', () => setOpen(!nav.classList.contains('open')));
    document.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape' || !nav.classList.contains('open')) return;
      setOpen(false);
      button.focus();
    });
    document.addEventListener('click', (event) => {
      if (!nav.contains(event.target) && !button.contains(event.target)) setOpen(false);
    });
  };

  /**
   * Puts a list in random order, in place.
   * @param {!Array<*>} items The list.
   */
  const shuffle = (items) => {
    for (let n = items.length - 1; n > 0; n--) {
      const other = Math.floor(Math.random() * (n + 1));
      [items[n], items[other]] = [items[other], items[n]];
    }
  };

  /**
   * Runs the home page carousel, a row of model cards. The row is put in random order on every
   * visit and slides on by one card every SLIDE_MS, endlessly, each card leaving on the left and
   * rejoining on the right.
   *
   * It rests while the pointer or the keyboard focus is on it, while the page is in a background
   * tab, and after the visitor presses Pause.
   */
  const startCarousel = () => {
    const strip = $('strip');
    if (!strip) return;
    const track = $('strip-track');
    const cards = [...track.children];
    if (cards.length < 2) return;
    shuffle(cards);
    cards.forEach((card) => track.appendChild(card));
    strip.classList.add('live');

    let paused = false;
    let engaged = false;      // pointer or focus is on the carousel
    let moving = false;
    let timer = 0;

    /** @return {number} The distance from one card to the next, in pixels. */
    const step = () => track.children[1].offsetLeft - track.children[0].offsetLeft;
    // Cards out of view cannot be reached by keyboard or read out until they slide in.
    const settle = () => {
      track.style.transition = 'none';
      track.style.transform = '';
      const inView = Math.round(track.parentNode.clientWidth / step());
      [...track.children].forEach((card, n) => { card.inert = n >= inView; });
      moving = false;
    };
    const glide = (from, to) => {
      track.style.transition = 'none';
      track.style.transform = `translateX(${from}px)`;
      track.getBoundingClientRect();      // makes the start position take effect before the move
      track.style.transition = `transform ${MOVE_MS}ms ease`;
      track.style.transform = `translateX(${to}px)`;
    };
    const move = (forward) => {
      if (moving) return;
      moving = true;
      [...track.children].forEach((card) => { card.inert = false; });
      const distance = step();
      if (forward) {
        glide(0, -distance);
        setTimeout(() => { track.appendChild(track.firstElementChild); settle(); }, MOVE_MS);
      } else {
        track.prepend(track.lastElementChild);
        glide(-distance, 0);
        setTimeout(settle, MOVE_MS);
      }
    };
    const schedule = () => {
      clearTimeout(timer);
      if (paused || engaged || document.hidden) return;
      timer = setTimeout(() => { move(true); schedule(); }, SLIDE_MS);
    };
    const setEngaged = (value) => { engaged = value; schedule(); };

    $('slide-prev').addEventListener('click', () => { move(false); schedule(); });
    $('slide-next').addEventListener('click', () => { move(true); schedule(); });
    $('slide-pause').addEventListener('click', () => {
      paused = !paused;
      $('slide-pause').textContent = paused ? 'Play' : 'Pause';
      schedule();
    });
    strip.addEventListener('mouseenter', () => setEngaged(true));
    strip.addEventListener('mouseleave', () => setEngaged(false));
    strip.addEventListener('focusin', () => setEngaged(true));
    strip.addEventListener('focusout', () => setEngaged(false));
    document.addEventListener('visibilitychange', schedule);
    window.addEventListener('resize', () => { if (!moving) settle(); });

    $('carousel-bar').hidden = false;
    settle();
    schedule();
  };

  /**
   * Runs the search box of the models page over the model cards already in the page. Each card
   * carries its searchable text (title, authors and topics, in lower case) as a data attribute.
   */
  const startCatalogue = () => {
    const grid = $('grid');
    if (!grid) return;
    const cards = [...grid.querySelectorAll('.card')];
    const draw = () => {
      const text = $('q').value.trim().toLowerCase();
      let shown = 0;
      cards.forEach((card) => {
        card.hidden = Boolean(text) && !card.dataset.text.includes(text);
        if (!card.hidden) shown++;
      });
      $('count').textContent = `${shown} of ${cards.length} shown`;
      $('empty').hidden = shown > 0;
    };
    $('q').addEventListener('input', draw);
    draw();
  };

  /** Switches the text panels of a model page when a tab is chosen. */
  const startTabs = () => {
    const tabs = $('record-tabs');
    if (!tabs) return;
    tabs.addEventListener('click', (event) => {
      const chosen = event.target.closest('button');
      if (!chosen) return;
      [...tabs.children].forEach((tab) => {
        tab.setAttribute('aria-selected', tab === chosen);
        $(`p-${tab.dataset.p}`).hidden = tab !== chosen;
      });
    });
  };

  /**
   * Runs the "Controls" button of the model viewer. On a narrow screen the viewer's control
   * panel is a sheet over the bottom of the window, opened and closed by this button. The sheet
   * also closes on Escape and when the viewer is scrolled out of sight.
   */
  const startViewerControls = () => {
    const button = $('cp-toggle');
    const app = $('app');
    if (!button || !app) return;
    const setOpen = (open) => {
      app.classList.toggle('cp-open', open);
      button.setAttribute('aria-expanded', String(open));
      button.lastElementChild.textContent = open ? 'Close controls' : 'Controls';
      // Brings the picture to the top of the window, clear of the sheet.
      if (open) button.scrollIntoView({block: 'start', behavior: 'smooth'});
    };
    button.addEventListener('click', () => setOpen(!app.classList.contains('cp-open')));
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && app.classList.contains('cp-open')) setOpen(false);
    });
    new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting && app.classList.contains('cp-open')) setOpen(false);
    }).observe(app);
  };

  /** Copies the citation text when its button is pressed. */
  const startCitation = () => {
    const button = $('copy-cite');
    if (!button || !navigator.clipboard) return;
    button.addEventListener('click', () => {
      navigator.clipboard.writeText($('cite').textContent).then(() => {
        button.textContent = 'Copied';
        setTimeout(() => { button.textContent = 'Copy citation'; }, COPIED_MS);
      });
    });
  };

  // A picture that fails to load leaves a plain "no preview" panel in its place.
  document.addEventListener('error', (event) => {
    const image = event.target;
    if (image.tagName !== 'IMG' || !image.closest('.thumb')) return;
    image.parentNode.classList.add('noimg');
    image.remove();
  }, true);

  startPreviewNote();
  startMenu();
  startCarousel();
  startCatalogue();
  startTabs();
  startCitation();
  startViewerControls();
})();
