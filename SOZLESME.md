# Parçalar arası sözleşme

## 1. grab/ps5grab (C, libchiaki)
- `ps5grab discover` → bulunan konsollar, satır başına JSON: {"host","name","state":"ready|standby"}
- `ps5grab register --host IP --account-id BASE64 --pin 12345678 --out data/regist.json` → kayıt bilgisini yazar (regist_key, rp_key, mac...). Çıkış kodu 0 = başarı.
- `ps5grab wake --host IP --regist data/regist.json`
- `ps5grab stream --host IP --regist data/regist.json [--res 720|1080] [--fps 30|60]`
  - stdout: ham video bit akışı (Annex-B H.264 ya da HEVC), başka hiçbir şey.
  - stderr: log; ilk satır `CODEC h264` ya da `CODEC hevc`.
  - Ses alınmaz/atılır. Kumanda girdisi gönderilmez (oyuncu kendi kumandasıyla oynar).
  - Bağlantı koparsa çıkış kodu != 0; yeniden başlatma server'ın işi.
- server bunu şöyle tüketir: `ps5grab stream ... | ffmpeg -probesize 32 -analyzeduration 0 -f <codec> -i - -f rawvideo -pix_fmt bgr24 -s 1280x720 -` (6 fps örnekleme okuyucuda, ffmpeg fps süzgeci kareyi ~170 ms geciktiriyordu; 2026-12-06)

## 2. server (Python, FastAPI, port 8090)
Kare kaynağı soyut: `ps5` (yukarıdaki boru), `video:<dosya>`, `klasor:<dizin>` (test için).
Boru hattı: kare → bölge kırp (oranlar 0-1) → OCR (RapidOCR) → kararlılık (metin MisreadWaitMs boyunca aynı kalınca kabul) → tekrar ayıkla → konuşmacı ayır ("Lucia: ...") → çeviri (Claude, yedek yerel) → yayın.

### WebSocket `/ws` (sunucu → istemci, JSON)
- `{"type":"sub","id":int,"speaker":str|null,"src":str,"tr":str,"ts":float}`  yeni altyazı
- `{"type":"clear"}`  ekrandaki altyazı silinsin (metin ekrandan kalktı)
- `{"type":"style", ...stil alanları}`  bağlanınca ve stil değişince
- `{"type":"status","state":"idle|connecting|streaming|error","detail":str}`
İstemci → sunucu: `{"type":"hello","client":"tv|panel"}`

### HTTP
- `GET /` panel (telefon için), `GET /api/state`, `POST /api/start`, `POST /api/stop`
- `GET/PUT /api/settings` (anahtar alanı yalnız yazılır, okunurken maskelenir: "sk-...abcd")
- `POST /api/test-sub` deneme altyazısı yayınlar
- `GET /api/frame.jpg` son kare (bölge seçimi için), `GET /api/history`
- Panel şifresi (2026-12-05): yazma/yan etkili uçlar (POST/PUT/DELETE + `GET /api/ps5/discover`) ev ağından 401 döner; oturum çerezi (HttpOnly, SameSite=Strict) ya da gerçek soket adresi 127.0.0.1/::1 (cloudflared, Access arkası; uvicorn `--no-proxy-headers`) gerekir. GET okuma uçları ve `/ws` (istemciden yalnız hello işlenir) şifresiz: TV bunları kullanır. `GET /api/auth` → `{"ok","set"}`; `POST /api/auth/password {"password"}` (şifre yokken herkes, varken yalnız girişli/yerel; 6-200 karakter); `POST /api/auth/login {"password"}` (art arda n. yanlışta n sn, en çok 10 sn bekletir). Özet scrypt ile data/panel_auth.json'da; unutulursa o dosya silinir.

### Ayarlar (data/settings.json)
region{top,bottom,left,right}, wait_ms, source_lang, target_lang, engine("claude"|"local"), claude_model, anthropic_api_key, game_name, instruction, glossary{en:tr}, style{font_size,bottom_percent,bg_opacity,text_color,bg_color,name_colors{}}, ps5{host,hdmi_input}

## Netleştirmeler (2026-12-04, Opus)
- `GET /api/state` → `{"state":"idle|connecting|streaming|error","detail":str,"source":str,"last_sub":{sub}|null,"engine_ready":bool}`
- `GET /api/history?limit=50` → `{"entries":[{"id","speaker","src","tr","ts"}]}` (yeniden eskiye)
- region mutlak oran: 0 ≤ left < right ≤ 1, 0 ≤ top < bottom ≤ 1 (ekranın sol-üstünden).
- style: font_size = 1080p'de px, bottom_percent 0-100, bg_opacity 0-1, renkler "#RRGGBB".
- `PUT /api/settings` kısmi birleştirme (gelen alanlar üzerine yazılır); anahtar alanı yoksa ya da maskeli değer gelirse eskisi korunur.
- `POST /api/test-sub` gövde isteğe bağlı `{"src","tr","speaker"}`; boşsa hazır örnek.
- CORS (`Access-Control-Allow-Origin: *`) yalnız tv_host IP'sinden gelen isteğe (/api/state, /api/settings, /api/start, /api/stop). /ws'de `null`/`file://` origin yalnız tv_host IP'si ya da girişli/yerel istemciden. `GET /api/settings` TV için de kullanılır (hdmi_input, style); şifresiz istekte `notify` ve `anthropic_api_key` yok.

## Sürüm 2 (2026-12-05, Opus): profiller, ek alan, otomatik başlama
- settings.profiles: {"<ad>": {"game_name", "region", "phone_region"|null, "glossary":{}, "instruction", "name_colors":{}}}; settings.active_profile: "<ad>". Etkin profilin alanları üst düzey region/glossary/... yerine geçer (üst düzey alanlar geriye uyumluluk için kalır = "Varsayılan" profil).
  Hazır profil "GTA 6": region {top .72, bottom .95, left .22, right .78}, name_colors {jason "#4FD1C5", lucia "#FF8FAB", cal "#B794F6"}, varsayılan isim rengi "#F5B83D"; phone_region henüz bilinmiyor (null, panelden seçilir).
- Ek alan "phone": phone_region doluysa her karede ayrıca okunur; kararlılık kuralları ayrı; sohbet balonları satır satır.
- WS: sub ve clear mesajlarına "area": "main"|"phone" eklenir (yoksa main). Phone mesajı: {"type":"sub","area":"phone","id","speaker","src","tr","ts"}; TV bunları sağ tarafta telefon kartında gösterir, son 4 mesaj, 12 sn sonra solar.
- settings.auto_start (bool, varsayılan true): PS5 hazır (discover ready) VE en az bir "tv" istemcisi bağlıyken otomatik başlar; PS5 standby/kapalı olunca ya da 60 sn hiç tv istemcisi yoksa durur. Durum için /api/state'e "auto": bool, "tv_clients": int eklenir. Elle Durdur, auto'yu PS5 bir kez kapanıp açılana kadar askıya alır.
- GET /api/profiles → {"active", "profiles":{...}}; PUT /api/profiles/{ad} gövde profil; DELETE /api/profiles/{ad}; POST /api/profiles/{ad}/activate.

## v2 ekleri (2026-12-05, server uygulaması)
- `GET /api/state` ek alanlar: "auto" (auto_start açık ve askıda değil), "auto_wait": "tv"|"ps5"|null (otomatik açıkken neyi beklediği; çalışıyorsa ya da kapalıysa null), "ps5_ready": bool (son yoklama), "tv_clients": int.
- TV istemcisi bağlanınca `{"type":"hello","client":"tv"}` göndermeli; sayılan yalnız bunlar. PS5 yoklaması 10 sn'de bir, yalnız TV bağlıyken. Otomatik durdurma yalnız otomatik başlatılmış oturuma uygulanır; otomatik oturum bekleme modundaki PS5'i uyandırmaz (elle başlatma uyandırır). "Kapalı" = standby ya da arka arkaya 2 yoklamada bulunamadı.
- Profil alanları: game_name, region, phone_region, glossary, instruction, name_colors, default_name_color. Üst düzey region/glossary/game_name/instruction/phone_region ve style.name_colors/style.default_name_color etkin profilin salt kopyasıdır; `PUT /api/settings` ile bu alanlar gelirse etkin profile yazılır (eski istemciler için), ama style.name_colors yok sayılır (profilin işi).
- WS "style" mesajı etkin profilin name_colors ve default_name_color'ını içerir; etkinleştirme, etkin profil kaydı ve silme sonrası yeniden yayınlanır.
- name_colors anahtarları küçük harf saklanır (sunucu küçültür); istemci eşleştirmesi büyük/küçük harfe duyarsız. Renkler "#RRGGBB" (büyük harf saklanır).
- Profil adı 1-40 karakter, "/" içermez. PUT eksik alanları mevcut profilden (yoksa etkin ayarlardan) tamamlar. Son profil silinemez (400); etkin profil silinirse ilki etkin olur. Yanıtlar `{"active","profiles"}`.
- Migrasyon: profiles yoksa mevcut ayarlar "Varsayılan" olur, yanına hazır "GTA 6" eklenir; etkin "Varsayılan" kalır.
- `POST /api/test-sub` gövdesinde isteğe bağlı "area": "main"|"phone". `GET /api/history` girdilerinde "area".
- Telefon: OCR satırları balonlara toplanır (satır aralığı dar + sol kenar hizalı = aynı balon); her balon bir mesaj, yakın zamanda gönderilen balon tekrar gönderilmez. Telefon alanı boşalınca `{"type":"clear","area":"phone"}`.
- Kare hızı 4 -> 6 fps (olcum/ ölçümü; OCR 4 iş parçacığıyla ~120 ms/kare).

## Sürüm 3 (2026-12-05, Opus): "Kapat" yerleşimi (kullanıcı isteği: Türkçe, İngilizcenin üstüne oyunun kendi altyazısı gibi otursun)
- settings.style.placement: "cover" (varsayılan) | "fixed" (eski: alttan sabit).
- sub mesajına eklenir: "box": {"left","top","right","bottom"} — İngilizce metnin (tüm satırlarının birleşimi) TAM KARE üzerindeki oranları (0-1, bölge değil tüm kare); "line_h": tek satır yüksekliğinin kare yüksekliğine oranı; "lines": İngilizce satır sayısı; "cover": "#RRGGBB" kutunun hemen dışındaki halkadan alınan ortanca renk; "text_color": "#RRGGBB" orijinal metnin baskın rengi (genelde beyaz); "name_color" (oyun adı kendi rengiyle yazıyorsa, yoksa null).
- TV cover modunda: kutuyu %4 genişletip cover rengiyle, kenarları 1-2 line_h yumuşak gradyanla solan bir yama çizer; Türkçe metni aynı merkezde, yazı boyutu ≈ line_h × kare yüksekliği × 0.78, satır sayısı gerekirse +1; oyun altyazı stili (beyaz, 2-3px siyah kontur + hafif gölge, kutu yok). Box yoksa fixed'e düşer.
- Telefon alanı için de aynı alanlar (area "phone"); TV telefon mesajında da cover kullanabilir (isteğe bağlı).

## Sürüm 4 (2026-12-05 gece, Opus kararı — Fable denetim bulguları)
- Erken kapatma: yeni metin ilk görüldüğü karede (kararlılık beklenmeden) `{"type":"cover","area","key","box","line_h","lines","cover","rows"}` yayınlanır; TV yamayı hemen çizer (Türkçe yok, yalnız yama). Aynı key ile gelen "sub" yamayı korur, üstüne Türkçe yazar. Metin değişirse yeni key ile yeni cover; eski yama yenisiyle değiştirilir (taşma olmasın diye iki kutunun birleşimi 300 ms).
- Asgari gösterim: "clear" gelince yama 150 ms içinde söner (kapatacak İngilizce kalmadı) ama Türkçe metin en az 0.8 sn, en çok 7 sn olmak üzere karakter/17 sn (2026-12-06: eski alt sınır 1.2 sn idi) dolana kadar kalır (Netflix TR okuma hızı). Çeviri clear'dan sonra gelirse ATILMAZ; son kutuda bu süre kadar gösterilir (yama olmadan, metin konturlu).
- Cover modunda clear gecikmesi (OCR kaçırma toleransı) 800 ms.
- rows: [{left,top,right,bottom}] satır kutuları (tam kare oranı); TV her satırı ayrı yamalar (box yine birleşim). Bölgede altyazıdan dikey olarak uzak (aralık > 0.8 line_h) öbekler altyazı sayılmaz; en ALTTAKİ bitişik öbek seçilir (tur 3: en büyük kuralı uzun tabelayı seçiyordu).
- ps5 yolunda ffmpeg `-threads 1` (Fable ölçümü: ~0.5 sn kazanç).
- (v2 düzeltme, 2026-12-05) Elle Durdur askısı şunlardan biriyle biter: PS5 bir kez standby/kapalı görülür YA DA 60 sn hiç tv istemcisi bağlı olmaz. Boştayken basılan Durdur askıya almaz.
- (v4 düzeltme, tur 3) Daktiloyla uzayan metin ve gösterilen satırın OCR varyantı aynı key'i korur; sunucu kutu, satır sayısı ya da örtme rengi değişince AYNI key ile cover gönderir, TV yamayı yerinde yeniden çizer (metin kalır).
- (v4 düzeltme) "Çeviri clear'dan sonra gelirse atılmaz" yalnız cover modunda ve box varken; fixed yerleşimde atılır.

## Sürüm 5 (2026-12-05 04:20, Opus kararı)
- Telefon balonları: her balon bir key alır (area "phone"). Sunucu balonları kareler arası metin eşleşmesiyle izler; balon kayınca aynı key ile yeni box'lu cover gönderir, balon kaybolunca {"type":"clear","area":"phone","key"} gönderir. Balonun çevirisi gelince {"type":"sub","area":"phone","key",...}. TV telefon alanında key başına yama+metin tutar (en çok 6), aynı key'li cover gelince yeniden konumlar. Telefonda kenar yumuşatma küçük (≤0.35 line_h), metin balonun içine sığacak şekilde küçülür; balon rengi cover'dan.
- Yalnız tabela: ana alanda, öğrenilmiş altyazı tabanının (son N altyazının alt kenarı ortancası) 2 line_h'den daha yukarısında kalan ve tabanla dikey olarak örtüşmeyen öbek altyazı sayılmaz (çevrilmez, kapatılmaz). Öğrenme yokken (ilk satırlar) profil bölgesinin alt %45'i kuralı.
- (2026-12-06, telefon/HDR işi) style.cover_gain: 0.5-1.5 (varsayılan 1.0). TV yama rengini (cover) bununla çarpar; akış SDR ölçülür, HDR gösterimde yama parlaklığını panelden eşlemek için. Gerçek HDR TV ile doğrulanmadı.
- (2026-12-06) TV ana alan Türkçe satır kırma (tv/js/satir.js): satır başına ≤42 karakter, en çok 2 satır hedefi, dengeli, noktalama/bağlaç sonrası tercih; 2 satıra sığmazsa 3. satıra izin (yazı küçülmez, TV console'da sayaç). Sözleşme alanları değişmedi.
- (2026-12-06) Telefon balonu "sub" mesajı zaten "speaker" taşır (split_speaker süzgeci). Yenilik: sunucu telefon konuşmacısı için de settings.auto_name_color çağırıp "style" yayınlar; TV telefon adını ana alandaki gibi profil name_colors (yoksa varsayılan) ile renklendirir (name_color doluysa o). Geri uyumlu, yeni alan yok.

## Sürüm 6 (2026-12-06, Opus kararı): ek bölgeler (bildirim, kutu)
- Profil alanı `areas`: [{"name": 1-30 karakter (profilde benzersiz), "region": {top,bottom,left,right}, "kind": "bildirim"|"kutu", "every_n": 1-30 (varsayılan 3)}], en çok 4. Eski profiller `[]` ile göçer; üst düzey `areas` etkin profilin kopyası (`PUT /api/settings` ile gelirse etkin profile yazılır).
- Her ek bölge kendi balon izleyicisiyle (v5 PhoneTracker kuralları) izlenir; OCR önbelleği ayrı (durağan karede OCR yok), OCR motoru paylaşılır. Ana alan her karede; ek bölgeler sırayla, bir karede en çok biri, her biri en erken `every_n` karede bir okunur.
- WS (geri uyumlu): ek bölge mesajları `area: "phone"` ile gider ve ayrıca `"zone": "<ad>", "kind": "bildirim"|"kutu"` taşır (cover, sub). Eski TV bunları key'li telefon balonu gibi çizer. Telefon ve ek bölge key'leri tek sayaçtan gelir (çakışmaz). Ek bölge boşalınca key'siz clear GÖNDERİLMEZ (yalnız balon başına key'li clear); key'siz `{"type":"clear","area":"phone"}` yalnız gerçek telefon alanınındır, ek bölge yamalarını silmez (yeni TV; eski TV siler). Bölgeler değişince eski ek bölge key'leri key'li clear ile silinir.
- Bildirimde (kind bildirim) çeviri bağlamı (önceki diyalog satırları) gönderilmez.
- Kısa bildirim: kutusu çeviri gelmeden kaybolsa da sub yayınlanır (son bilinen kutuyla). TV: kind bildirim Türkçesi İngilizce gidince de readMs (karakter/17 sn, 0.8-7 sn) dolana kadar yamasız kalır; key'i ekranda olmayan bildirim sub'ı yalnız metin olarak readMs kadar gösterilir. TV'de aynı anda tutulan telefon + ek bölge yaması en çok 10.
- Yok sayılacak ifadeler (statik HUD) bu sürümde yok.

## Sürüm 7 (2026-12-06): TV altyazı stili
- `style.theme`: "mevcut" (varsayılan, bugünkü görünüm) | "kontur" | "serit" | "sinema". Genel ayar (profilden bağımsız); doğrulama dışı değer 400. Eski settings.json'da yoksa "mevcut" gelir, eski TV bilinmeyen alanı yok sayar (geri uyumlu). WS "style" mesajında gider.
- TV: body'ye `th-<tema>` sınıfı (mevcut = sınıf yok); CSS tv/css/tv.css, yazı tipleri tv/fonts (OFL). serit/sinema'da konuşmacı adı ayrı satırda, iki nokta yok, büyük harf. Yalnız cover yerleşimindeki Türkçe (.ctr) ve telefon/bildirim etkilenir; "fixed" yerleşim satırları değişmez.

## Sürüm 8 (2026-12-06): yok sayılacak ifadeler, geçmiş sınırı
- Profil alanı `ignore`: metin listesi, en çok 50 madde, her biri ≤60 karakter (boşluklar tek boşluğa indirilir, tekrarlar atılır; aşımda 400). Eski profiller `[]` ile göçer; üst düzey `ignore` etkin profilin kopyasıdır (`PUT /api/settings` ile gelirse etkin profile yazılır). Yanıtlarda `/api/settings` ve `/api/profiles` içinde görünür; eski istemci/TV bilinmeyen alanı yok sayar (geri uyumlu).
- Eşleşme: OCR satırı (ana alan, telefon, ek bölgeler) tüm satır olarak, düz metin, büyük/küçük harf duyarsız; `*` joker (regex yok). Eşleşen satır `clean_line` ile süzülür: çevrilmez, yama yapılmaz. Yalnız rakam/para/saat/yüzde satırları (harf sayısı < 2: "$1,250", "12:45", "87%") zaten hep süzülür.
- Geçmiş tablosu en son 5000 satırı tutar (her 100 eklemede bir temizlik); elle düzeltmeler (ovr) etkilenmez.

## Gecikme ölçümü (2026-12-06, geri uyumlu ek)
- Ana alan `sub` mesajına `"lat": {"stable","req","resp","pub"}` eklenir: metnin ilk görüldüğü karenin (ffmpeg'den geliş anı) zamanından ms; kararlı kabul, Claude isteğinin gönderilişi ve cevabı (önbellekten/yerel motordan gelince null), WS yayını. Spekülatif istekte req < stable olabilir. Eski istemci alanı yok sayar.
- `GET /api/state` ek alanlar: `"lat"`: son 20 ana alan altyazısının aşama ortancaları (aynı anahtarlar, veri yoksa null), `"lat_n"`: örnek sayısı. Sunucu logunda her altyazı için `gecikme {...}` satırı.
- fixed yerleşimde yeni metin görülünce (spekülatif çevirinin başladığı kare) ekrandaki eski Türkçe için `{"type":"clear","area":"main"}` hemen gönderilir; bekleyen çeviri geçersiz kılınmaz.

## Sürüm 9 (2026-12-06): Kapat yaması "kutu", titreme
- `style.patch`: "kutu" (varsayılan) | "oyun" (eski: yama rengi oyundan ölçülen `cover`). Genel ayar; doğrulama dışı değer 400; eski settings.json'da yoksa "kutu". WS "style" mesajında gider; alan yoksa TV "kutu" kabul eder.
- Neden: `cover` rengi 8 bit SDR akıştan ölçülür, TV HDMI'yi HDR gösterir; renk eşleşmez (leke), her karede yeniden ölçülen renk/konum yamayı titretir.
- TV kutu: ana alanda tek koyu kutu (renk ve köşe temadan: CSS `--kutu`, `--kutu-r`; varsayılan rgba(14,15,18,.93)), İngilizce kutusunu kenar payıyla (yatay 0.6, dikey 0.4 line_h) ve Türkçe metni kaplar, kenar 0.4 line_h yumuşak. Aynı key boyunca aynı öğe yerinde kalır, yalnız büyür; dikeyde eskisiyle örtüşmeyen kutu gelince taşınır. Yeni key'de eski kutu ve Türkçesi hemen kalkar (300 ms birleşim yok). Türkçe hep beyaz (`text_color` yok sayılır). `cover`, `cover_gain`, `rows` kullanılmaz. Telefon/ek bölge yamaları değişmedi (renk `cover`'dan).
- Sunucu kutu modunda: küçük harf içermeyen yeni metin (plaka, HUD, tabela) art arda 2 karede (benzer) görülmeden `cover` yayınlanmaz (tek karelik okuma kutu yakıp söndürmesin); küçük harfli diyalog ilk karede kapanır. Aynı key'le tazeleme yalnız kutu bir kenardan 0.3 line_h'den fazla dışarı taşınca (daktilo, yeni satır, kayma); renk, küçülme ve titreme tazelemez. "oyun" modunda v4 kuralları aynen.

## Sürüm 10 (2026-12-06): TV durum paneli, kumandadan Başlat/Durdur
- `GET /api/state` ek alanlar (geri uyumlu): "profile" (etkin profil adı), "game" (game_name), "engine" ("claude"|"local", ayardaki), "area" (son cover/sub'ın alanı: "main" | "phone" | ek bölge adı | null).
- settings.tv_host (varsayılan "", özel ağ IP'si ya da boş; yalnız girişli `PUT /api/settings` ile değişir). Yalnız bu IP'nin gerçek soket adresinden `POST /api/start` ve `POST /api/stop` panel şifresi ve Origin denetimi olmadan kabul edilir (TV kumandası; yanıta `Access-Control-Allow-Origin: *`). Diğer tüm yazma uçları ve diğer IP'ler için v(şifre) koruması aynen. Uvicorn `--no-proxy-headers` olduğundan başlık sahteciliği yok; aynı LAN'da IP taklidi riski kabul edildi.
- TV: Mavi (406; klavyede B) durum panelini açar/kapatır, açıkken 1 sn'de bir `/api/state` okur (sol üst köşe, 560 px). Kırmızı (403; klavyede R) çalışıyorsa (streaming/connecting) `/api/stop`, değilse `/api/start` çağırır; 2 sn "Çeviri durduruldu / başladı" bildirimi. Hizalama modunda Kırmızı/Mavi eskisi gibi ölçek tuşudur.
- (v10 düzeltme) `GET /api/state` "running": işçi canlı mı (PS5 kopukken state "error" olsa da true); Kırmızı buna göre durdurur/başlatır. `POST /api/stop` işçi 30 sn içinde durmazsa 202 döner. Şifresiz TV istisnası start kaynağını yalnız şifresiz istekte ps5e sabitler. TV durum paneli Bölge/EN/TR için son yayınlanan sub ve bölgesini birlikte tutar.

## Sürüm 11 (2026-12-06, Opus onayı): hibrit çeviri (yerel önce, Claude yerinde)
- settings.hybrid (bool, varsayılan true; eski settings.json'da yoksa true; bool dışı değer 400). Panelde "Hızlı önizleme".
- Koşul: hybrid açık, engine "claude", yerel model hazır (en->tr), API anahtarı var, Claude kesinti penceresinde (30 sn) değil. Elle düzeltme ya da önbellek isabetinde yerel çalışmaz. Koşul yoksa davranış v10 ile aynı.
- Akış (ana alan, telefon, ek bölgeler): Claude isteği başlar, yerel çeviri hemen `sub` olarak yayınlanır (`"engine":"local"`); Claude cevabı gelince AYNI `id` (ve cover'da aynı `key`) ile ikinci `sub` (`"engine":"claude"`, ana alanda aynı `ts`). Claude yerelden önce biterse yalnız Claude sub'ı gider.
  - Claude metni yerelle aynıysa ikinci sub yok. NOISE/şüpheli/ret: ana alanda `{"type":"clear","area":"main"}`, telefonda o key için clear.
  - Satır bu arada değiştiyse (bayat) ya da oturum bittiyse ikinci sub yok; Claude sonucu önbelleğe girer. Geçmiş (history) satırı her durumda Claude çevirisiyle güncellenir (elle düzeltme varsa dokunulmaz).
  - Telefon/ek bölgede balon ekrandan gittiyse ikinci sub gönderilmez (TV bildirim notunu ikinci kez göstermesin).
- `sub` mesajlarına `"engine"`: "claude"|"local"|"cache" eklenir (geri uyumlu). Gecikme `lat` iki sub'da da var; /api/state ortancaları yalnız ilk görünen sub'ı sayar, ikincisi logda `gecikme claude {...}`.
- TV: aynı key'li ikinci sub kutuyu bozmadan metni solmadan yerinde değiştirir, okuma süresi yeni metinle baştan sayılır; fixed yerleşimde aynı id önceki satıra kaymaz, telefon kartında (kutusuz) aynı id'li kart değişir. Eski TV: cover yolunda metin kısa solmayla değişir; fixed ve kutusuz telefon kartında yerel ve Claude satırları ikisi de görünür (TV güncellenmeli).
