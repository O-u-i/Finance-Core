(() => {
  const controls = document.querySelector('[aria-label="Commodity registry filters"]');
  const search = controls?.querySelector('input[type="search"]');
  const direction = controls?.querySelector('.sort-direction');
  const table = document.querySelector('[aria-label="Commodity registry"] table');
  const row = table?.querySelector('tbody tr');
  if (!search || !direction || !row) return { ok: false, reason: 'Synthetic commodity controls are missing.' };
  const searchBox = search.getBoundingClientRect();
  const directionBox = direction.getBoundingClientRect();
  const sameRow = Math.abs(searchBox.bottom - directionBox.bottom) <= 1;
  const rowHeight = row.getBoundingClientRect().height;
  const wrapper = table.closest('.table-wrap');
  const hasOverflow = wrapper.scrollWidth > wrapper.clientWidth + 1;
  const cue = wrapper.nextElementSibling?.matches('.table-scroll-cue') ? wrapper.nextElementSibling : null;
  const cueIsVisible = cue?.getClientRects().length > 0 && cue.textContent.includes('view more columns');
  const scrollIndicator = !hasOverflow || (wrapper.classList.contains('table-wrap--overflowing') && cueIsVisible && wrapper.getAttribute('aria-describedby') === cue.id);
  const keyboardScrollable = wrapper.tabIndex >= 0 && getComputedStyle(wrapper).overflowX !== 'visible';
  const noPageOverflow = document.documentElement.scrollWidth <= innerWidth + 1;
  return { ok: sameRow && rowHeight <= 100 && scrollIndicator && keyboardScrollable && noPageOverflow, sameRow, rowHeight, hasOverflow, scrollIndicator, cueIsVisible, keyboardScrollable, noPageOverflow };
})()
