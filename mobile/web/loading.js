// Remove the loading placeholder once Flutter paints its first frame.
// External file so the CSP needs no inline scripts.
window.addEventListener('flutter-first-frame', function () {
  var loading = document.getElementById('loading');
  if (loading) loading.remove();
});
