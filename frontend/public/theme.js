// Applies a saved light/dark choice before the page paints, so there's no flash of the other theme.
// With no saved choice the page follows the system setting (color-scheme: light dark in styles.css).
try {
  var t = localStorage.getItem('syntro-theme');
  if (t === 'light' || t === 'dark') document.documentElement.dataset.theme = t;
} catch (e) {}
