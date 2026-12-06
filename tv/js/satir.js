// Saf satir kirma (tarayici + node): kelime bolunmez, satirlar yaklasik esit, mumkunse noktalama/baglac sonrasi.
// NBSP ayrac degil: "Ad: metin" gibi bagli parcalar tek kelime sayilir.
(function (g) {
  var BAGLAC = /^(ve|ama|fakat|ki|ile|veya|ya|çünkü|ancak|yoksa|oysa|hem)$/i;
  function kir(text, max) {
    max = max || 42;
    var w = String(text == null ? '' : text).split(/[ \t\r\n]+/).filter(Boolean);
    if (!w.length) return [];
    var N = w.length, len = function (a, b) { return w.slice(a, b).join(' ').length; }, total = len(0, N);
    if (total <= max) return [w.join(' ')];
    // satir sonu noktalama ya da baglactan sonra gelirse kesmek tercih edilir
    var bonus = function (i) { var s = w[i - 1]; return /[,.;:!?…—–]$/.test(s) || BAGLAC.test(s) ? 12 : 0; };
    for (var n = Math.ceil(total / max); n <= N; n++) {
      var ideal = total / n, best = [], pick = [], k, i, j;
      for (k = 0; k <= n; k++) { best[k] = []; pick[k] = []; }
      best[0][0] = 0;
      for (k = 1; k <= n; k++) for (i = k; i <= N; i++) for (j = k - 1; j < i; j++) {
        if (best[k - 1][j] === undefined) continue;
        var l = len(j, i);
        if (l > max && i - j > 1) continue; // tek kelime max'i asarsa tasar, bolunmez
        var c = best[k - 1][j] + (l - ideal) * (l - ideal) - (k > 1 ? bonus(j) : 0);
        if (best[k][i] === undefined || c < best[k][i]) { best[k][i] = c; pick[k][i] = j; }
      }
      if (best[n][N] === undefined) continue;
      var out = [], e = N;
      for (k = n; k >= 1; k--) { var s = pick[k][e]; out.unshift(w.slice(s, e).join(' ')); e = s; }
      return out;
    }
    return [w.join(' ')];
  }
  var api = { kir: kir };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else g.Satir = api;
})(typeof window !== 'undefined' ? window : this);
