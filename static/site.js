/**
 * @fileoverview Behaviour shared by the site's pages: the model catalogue on the home page, and
 * the text tabs and citation button on a model page. Every page works without it; the catalogue
 * is then a plain list of all models and a model page shows its first tab.
 */
(() => {
  'use strict';

  /** How long the citation button reads "Copied", in milliseconds. */
  const COPIED_MS = 1500;

  /**
   * @param {string} id An element id.
   * @return {?HTMLElement} The element, or null if this page has none.
   */
  const $ = (id) => document.getElementById(id);

  /**
   * Runs the search box, topic menu and sort menu over the model cards already in the page.
   * Each card carries its year, title, topics and searchable text as data attributes.
   */
  const startCatalogue = () => {
    const grid = $('grid');
    if (!grid) return;
    const cards = [...grid.querySelectorAll('.card')];
    const order = {
      new: (a, b) => b.dataset.year - a.dataset.year,
      old: (a, b) => a.dataset.year - b.dataset.year,
      az: (a, b) => a.dataset.title.localeCompare(b.dataset.title),
    };
    // The order the page was written in breaks ties, so "Newest first" matches the page as built.
    const written = new Map(cards.map((card, n) => [card, n]));

    const draw = () => {
      const text = $('q').value.trim().toLowerCase();
      const topic = $('topic').value;
      let shown = 0;
      cards.forEach((card) => {
        const topicOk = !topic || card.dataset.topics.split('|').includes(topic);
        const textOk = !text || card.dataset.text.includes(text);
        card.hidden = !(topicOk && textOk);
        if (!card.hidden) shown++;
      });
      const by = order[$('sort').value];
      cards.slice().sort((a, b) => by(a, b) || written.get(a) - written.get(b))
          .forEach((card) => grid.insertBefore(card, $('empty')));
      $('count').textContent = `${shown} of ${cards.length} shown`;
      $('empty').hidden = shown > 0;
    };
    $('q').addEventListener('input', draw);
    $('topic').addEventListener('change', draw);
    $('sort').addEventListener('change', draw);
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

  startCatalogue();
  startTabs();
  startCitation();
})();
