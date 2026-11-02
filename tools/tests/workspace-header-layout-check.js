(() => {
  const button = document.querySelector('.workbench-session .select-custom > button');
  const value = button?.querySelector('span:first-child');
  const logo = document.querySelector('.workbench-logo');
  const signOut = document.querySelector('.workbench-session > button');
  if (!button || !value || !logo || !signOut) return { ok: false, reason: 'Workspace controls are missing.' };
  const buttonBounds = button.getBoundingClientRect();
  const logoBounds = logo.getBoundingClientRect();
  const signOutBounds = signOut.getBoundingClientRect();
  const visible = value.scrollWidth <= value.clientWidth + 1;
  const overlaps = (a, b) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
  const separated = !overlaps(logoBounds, buttonBounds) && !overlaps(buttonBounds, signOutBounds);
  return { ok: visible && separated, visible, separated, available: value.clientWidth, needed: value.scrollWidth };
})()
