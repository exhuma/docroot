/**
 * Runbook progress: tick boxes, collapsing, progress bar and reset.
 *
 * Each `.runbook` element carries `data-runbook` (document and runbook
 * name); each `.runbook-step` carries `data-step`.  The ticked step
 * IDs of a runbook are stored as a JSON array in localStorage under
 * `sphinx-runbook:<data-runbook>`.  IDs of steps that no longer exist
 * are ignored and dropped on the next save.
 */
;(function () {
  'use strict'

  const PREFIX = 'sphinx-runbook:'

  /**
   * Read the ticked step IDs of a runbook.
   * @param {string} key Runbook key.
   * @returns {Set<string>} Ticked step IDs.
   */
  function load(key) {
    try {
      return new Set(JSON.parse(localStorage.getItem(PREFIX + key) || '[]'))
    } catch {
      return new Set()
    }
  }

  /**
   * Store the ticked step IDs of a runbook; drop the entry when empty.
   * @param {string} key Runbook key.
   * @param {Set<string>} ticked Ticked step IDs.
   */
  function save(key, ticked) {
    try {
      if (ticked.size === 0) {
        localStorage.removeItem(PREFIX + key)
      } else {
        localStorage.setItem(PREFIX + key, JSON.stringify([...ticked]))
      }
    } catch {
      // Storage unavailable (e.g. disabled): progress lasts until reload.
    }
  }

  /**
   * Build the progress bar with its reset button.
   * @returns {{bar: HTMLElement, meter: HTMLProgressElement,
   *   label: HTMLElement, reset: HTMLButtonElement}}
   */
  function buildBar() {
    const bar = document.createElement('div')
    bar.className = 'runbook-bar'
    const meter = document.createElement('progress')
    const label = document.createElement('span')
    label.className = 'runbook-count'
    label.setAttribute('aria-live', 'polite')
    const reset = document.createElement('button')
    reset.type = 'button'
    reset.className = 'runbook-reset'
    reset.textContent = 'Reset'
    bar.append(meter, label, reset)
    return { bar, meter, label, reset }
  }

  /**
   * Wire one runbook element.
   * @param {HTMLElement} book The `.runbook` element.
   */
  function setup(book) {
    const key = book.dataset.runbook
    const steps = [...book.querySelectorAll(':scope .runbook-step')]
    const ids = new Set(steps.map((step) => step.dataset.step))
    const ticked = new Set([...load(key)].filter((id) => ids.has(id)))
    const { bar, meter, label, reset } = buildBar()
    meter.max = steps.length
    book.prepend(bar)

    function render() {
      for (const step of steps) {
        const done = ticked.has(step.dataset.step)
        step.classList.toggle('runbook-done', done)
        step.querySelector('.runbook-tick').setAttribute('aria-checked', String(done))
      }
      meter.value = ticked.size
      label.textContent = `${ticked.size} / ${steps.length}`
      book.classList.toggle('runbook-complete', ticked.size === steps.length)
    }

    for (const step of steps) {
      step.open = !ticked.has(step.dataset.step)
      step.querySelector('.runbook-tick').addEventListener('click', (event) => {
        // Keep the click from also toggling the <details> element.
        event.preventDefault()
        const id = step.dataset.step
        if (ticked.has(id)) {
          ticked.delete(id)
          step.open = true
        } else {
          ticked.add(id)
          step.open = false
        }
        save(key, ticked)
        render()
      })
    }

    reset.addEventListener('click', () => {
      if (!window.confirm('Clear all ticks of this runbook?')) return
      ticked.clear()
      save(key, ticked)
      for (const step of steps) step.open = true
      render()
    })

    book.classList.add('runbook-ready')
    render()
  }

  function init() {
    document.querySelectorAll('.runbook[data-runbook]').forEach(setup)
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init)
  } else {
    init()
  }
})()
