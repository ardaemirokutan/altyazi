const test = require('node:test'), assert = require('node:assert');
const { kir } = require('../js/satir.js');

test('kisa metin tek satir', () => assert.deepStrictEqual(kir('Tamam, evet.'), ['Tamam, evet.']));
test('bos metin', () => assert.deepStrictEqual(kir('  '), []));
test('iki satir, dengeli, <=42, kelime bolunmez', () => {
  const t = "Ona güvenmek zorundayız. Sonuçta o plakaları bizim için değiştirdi.";
  const l = kir(t);
  assert.strictEqual(l.length, 2);
  assert.ok(l.every((x) => x.length <= 42));
  assert.strictEqual(l.join(' '), t);
  assert.ok(Math.abs(l[0].length - l[1].length) <= 12);
});
test('noktalamadan sonra kirilir', () => {
  const l = kir('Bunu yapmak zorunda değilsin, ama yine de teşekkür ederim sana.');
  assert.strictEqual(l[0], 'Bunu yapmak zorunda değilsin,');
});
test('3 satir gerekirse 3 satir', () => {
  const t = 'Bu çok uzun bir cümle ve iki satıra sığmıyor çünkü gerçekten çok fazla kelime içeriyor ve hâlâ bitmedi bitmeyecek';
  const l = kir(t);
  assert.strictEqual(l.length, 3);
  assert.ok(l.every((x) => x.length <= 42));
  assert.strictEqual(l.join(' '), t);
});
test('NBSP ile bagli ad ayrilmaz', () => {
  const l = kir('Lucia: Ona güvenmek zorundayız artık, çünkü başka çaremiz kalmadı bizim.');
  assert.ok(l[0].startsWith('Lucia: Ona'));
});
test('42den uzun tek kelime tasar ama bolunmez', () => assert.deepStrictEqual(kir('a'.repeat(50)), ['a'.repeat(50)]));
