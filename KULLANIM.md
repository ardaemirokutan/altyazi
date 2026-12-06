# Altyazı: kullanım

## 1. İlk kurulum (bu sırayla, bir kez)

### 0) Güvenlik duvarı
8090 yalnız ev ağına açıldı (diğer servislerle aynı kural).

### 1) TV geliştirici modu: zaten hazır
Host IP zaten `192.168.1.56` (sunucu), sunucu TV'ye bağlanıp kimliğini okudu. Bir şey yapma.

### 2) Samsung girişi (sertifika)
1. PC başına geç, Claude'a "PC başındayım" yaz. Claude sertifika dinleyicisini ve PC tünelini sunucudan açar (5 dk süre).
2. Masaüstündeki **SamsungGiris** kısayoluna çift tıkla.
3. Samsung hesabınla giriş yap. Şifreyi yalnız sen yazarsın.
4. "Giriş tamam" yazınca Claude'a "girdim" yaz.
Not: giriş adresi her sertifika.py açılışında değişir; her seferinde yeni yazdırılan URL'yi kullan, yoksa "Giriş başarısız" çıkar.

### 3) TV'ye kurulum
1. Claude `tv/araclar/kur.sh` çalıştırır (paketle, imzala, kur, başlat). TV IP değiştiyse `./kur.sh <IP>`.
Kurulunca uygulama açılır ve sunucuya WS ile bağlanır.

### 4) PS5 bağlama
1. PC'de CouchSubs kapalı olsun.
2. Önce PSN Account-ID'yi hazırla (8 bayt base64, 12 karakter). PC'deki chiaki-ng'de "PSN Login" ya da "Public Lookup" ile bulunur (grab/README.md).
3. Panel > Ayar > PS5: PS5 IP adresini yaz (PS5'te Ayarlar > Ağ > Bağlantı Durumu; menü adı doğrulanmadı), TV HDMI girişini seç, Account-ID kutusunu doldur.
4. Şimdi PS5: Ayarlar > Sistem > Uzaktan Oynatma > Cihazı Bağla. 8 haneli PIN çıkar, kısa süre geçerli.
5. PIN'i paneldeki PIN kutusuna yaz, "PS5'i bağla"ya bas. "PS5 bağlandı" çıkarsa `data/regist.json` oluştu.
Hesap: chiaki-ng'nin PSN girişindeki Account-ID (git'e yazılmaz). Not: "console refused the registration search / Connection refused" = yanlış IP (DHCP değiştirdi); PS5'i 9302'ye SRCH paketiyle bul.

### 5) Panel şifresi
1. Evdeki ağdan paneli ilk açınca "Şifre belirle" ekranı çıkar. En az 6 karakterlik bir şifre yaz, "Şifreyi kaydet"e bas.
2. Sonraki açılışlarda "Panel şifresi" ekranı çıkar, şifreyi yazıp "Giriş"e bas.
3. Değiştirmek için: Ayar > Panel şifresi > Yeni şifre > "Panel şifresini değiştir". Diğer cihazlar yeniden giriş yapar.
4. Dışarıdan (altyazi.example.com) şifre sorulmaz, o yol zaten Cloudflare girişiyle korunur.
5. Şifreyi unutursan `data/panel_auth.json` dosyasını sil, panel yeniden "Şifre belirle" der.

## 2. Günlük kullanım
1. ÖNCE PS5'i aç.
2. SONRA TV'de Altyazı uygulamasını aç. Otomatik başlar.
   - Neden bu sıra: PS5 açılırken TV'yi kendi HDMI girişine geçirebilir (HDMI-CEC, Anynet+) ve uygulama kapanır. Ters sıra istersen PS5'te Ayarlar > Sistem > HDMI > "HDMI Cihaz Bağlantısı"nı kapat (menü adı doğrulanmadı).
3. Panel: https://altyazi.example.com (telefondan). Canlı sekmesinde Başlat/Durdur ve "Deneme gönder" var.
4. Panelde TV HDMI girişini değiştirirsen TV uygulamasını kapatıp yeniden aç.

5. Deneme gönder ile gelen yazı 6 sn sonra kendiliğinden silinir.

## 3. Kumanda tuşları (tv/js/app.js)
1. Yukarı / Aşağı: yazı boyutu büyür / küçülür.
2. Tamam (OK): bağlantı durumu 3 sn görünür.
3. Yeşil (ya da klavyede K): hizalama modu açılır/kapanır.
   - Oklar: kaydır. Kırmızı: ölçek küçült. Mavi: ölçek büyüt.
   - Yeşil, Tamam ya da Geri: bitir ve kaydet.
4. Info ya da Sarı: sunucu adresi ayarı (4 sayı + port).
   - Sol/Sağ: alan seç. Yukarı/Aşağı ya da rakam tuşları: değer. Tamam: kaydet. Geri: vazgeç.
5. Geri: uygulamadan çıkar (ayar ekranındaysan yalnız ayarı kapatır).
6. OK (ortadaki tuş; ya da 123 menüsünde Mavi): durum paneli sol üst köşede açılır/kapanır (çeviri açık mı, PS5 bağlı mı, oyun, hangi bölge, son İngilizce ve Türkçe satır, gecikme, motor). Her saniye tazelenir; altında tuş listesi yazar.
7. Oynat/Duraklat (ya da 123 menüsünde Kırmızı): çeviriyi durdurur ya da başlatır; ekranda 2 sn "Çeviri durduruldu" / "Çeviri başladı" yazar. (Hizalama modunda Kırmızı/Mavi ölçek tuşudur.)
   - Bu iki uç yalnız TV'nin IP'sinden şifresiz çalışır (ayar `tv_host`, varsayılan boş; panelden girilir). TV IP'si değişirse panelden güncelle.

## Yeni özellikler (panel)

### Ek bölgeler (Bölge sekmesi)
1. Bölge > "Ek bölgeler" > "Ek bölge ekle" (en çok 4).
2. Adını yaz, türü seç: "Bildirim" ya da "Kutu / hedef" (görev hedefi, yardım kutusu).
3. Kareyi yenile, kutuyu sürükleyip köşelerinden boyutlandırarak yazının üstüne koy.
4. Dar çiz: HUD sayıları (can, para, mermi) kutuya girmesin, yoksa çevrilmeye çalışılır.
5. "Bölgeleri kaydet"e bas.
6. Bildirim kısa sürse de Türkçesi okunacak kadar ekranda kalır.
7. GTA VI'da oyunun altyazı ayarında Background (arka plan) seçeneği varsa aç. Menü adı doğrulanmadı.

### Geçmiş: düzeltme (Canlı > Geçmiş)
1. Düzenle: Türkçeyi değiştir, "Kaydet"e bas. Aynı cümle bundan sonra hep bu çeviriyle gelir.
2. Sözlüğe ekle: açılan kutuya İngilizce kelimeyi ve Türkçe karşılığını yaz, "Sözlüğe ekle"ye bas.
3. Yeniden çevir: çeviriyi yeniden ürettirir. Elle düzeltilmiş satırda çalışmaz ("Elle düzeltilmiş, yeniden çevrilmez").

### Çeviri sekmesi
1. Görülen isimler: oyunda geçen konuşmacı adları görünür. Dokununca ad, çevrilmeyen isim olarak sözlüğe girer.
2. Yeni konuşmacıya sunucu kendisi bir renk verir. Görünüm > Konuşmacı renkleri'nden değiştirebilirsin.

### Görünüm: Yama parlaklığı
1. TV oyunu HDR gösteriyorsa yama çevresinden koyu ya da açık kalabilir. Görünüm > "Yama parlaklığı"nı TV'ye bakarak ayarla.

## 4. Sorun olursa
1. "PS5 başka bir Remote Play'e bağlı, PC'de CouchSubs'ı kapat": CouchSubs'ı kapat. Sunucu 30 sn'de bir yeniden dener.
2. "PS5 (...) bulunamadı: kapalı mı ya da ağda değil mi?": PS5 kapalı ya da IP yanlış. Ayar > PS5 IP'sini kontrol et.
3. "PS5 bekleme modunda": PS5 dinlenmede. Açılınca otomatik başlar.
4. "PS5 adresi ya da kayıt (data/regist.json) yok": 1-4 adımını yap.
5. Panel uyarısı "Görüntü N sn'dir gelmiyor": PS5 ekranı donmuş olabilir. PS5'i dinlenmeye alıp aç.
6. Panel uyarısı "Çeviri N kez başarısız: API anahtarını kontrol et": Ayar > Claude API anahtarı.
7. "Çeviri motoru yok ya da hata verdi": aynı, anahtar ya da internet.
8. "Sunucu N dk'dır hata veriyor": `docker compose logs` çıktısına bak.
9. "Sunucuya ulaşılamıyor": sunucu kapalı ya da internetin gitti.
10. TV'de "Bağlı değil": Info/Sarı ile adresi `192.168.1.56:8090` yap.
11. TV IP'si değişirse: `./kur.sh <yeni IP>` çalıştır. PS5 IP'si değişirse sunucu ağı tarayıp yeni adresi kendisi bulur ("PS5 yeni adreste bulundu"); bulamazsa Ayar > PS5 IP'sini elle güncelle.
12. "Elle durduruldu": PS5 kapanınca ya da TV 1 dk kapalı kalınca kendiliğinden devam eder.
13. Panel "Panel şifresi" isterse: şifreyi yaz. Unuttuysan Bölüm 1, adım 5'e bak.
14. Yama koyu ya da açık kalıyorsa (HDR): Görünüm > Yama parlaklığı.
15. HUD sayıları çevriliyorsa: Bölge sekmesinde ek bölge kutusunu daralt.
16. Deneme yazısı 6 sn sonra silinir, bu normal.
17. Claude'a 'kontrol et' de: araclar/kontrol.sh

## 5. Maliyet
1. Model haiku-5-5: girdi $0.10 / milyon token, çıktı $0.50 / milyon token.
2. Gerçek ölçüm: 29 istek = 0.0016$.
3. Panelde Canlı sekmesi: "Tahmini maliyet: bugün / bu ay". Tahmindir, fatura değildir.
