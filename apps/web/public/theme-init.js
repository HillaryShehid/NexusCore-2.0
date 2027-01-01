// Set the saved theme before first paint so the page never flashes wrong.
// Served as a file (not inline) so the strict script-src CSP allows it.
(function () {
  var theme = 'dark';
  try {
    var prefix = location.pathname.indexOf('/demo') === 0 ? 'nexuscore.demo.' : '';
    var saved = localStorage.getItem(prefix + 'nexuscore.theme_v1');
    if (saved === 'light' || saved === 'dark') theme = saved;
  } catch (error) {}
  document.documentElement.setAttribute('data-theme', theme);
  document.documentElement.style.colorScheme = theme;
})();
