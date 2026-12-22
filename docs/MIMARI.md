# MİMARİ · pc_graphics

> Uygulamanın nasıl kurulduğu ve yeni bir sahnenin nasıl ekleneceği. Durum ve ölçümler `docs/DURUM.md`'de; her sahnenin
> kendi panosu `docs/<sahne>/`.

## Bir bakışta

Tek program, `build\pc_graphics.exe`. Açılınca **galeri**: sahneler numaralı bir listede, seçilenin resmi büyük bir kartta.
Enter ile sahne açılır: **yükleme ekranı** sahnenin adımlarını gösterirken sahne bir işçi iş parçacığında yüklenir
(derleme, dünya kurma; pencere bu sırada da canlı kalır). Sahne çalışırken üstünde **ortak arayüz** durur; Esc galeriye
döndürür, sahne bütün ekran kartı kaynaklarını bırakır.

```
src/
  app/        uygulama: pencere, galeri, yükleme, sahne üstü arayüz, yardım, bildirimler, sahne kaydı
    scene.h       sahne sözleşmesi (app::Scene) — her sahne bunu uygular
    registry.cpp  sahnelerin listesi (galeri sırası)
    app.cpp       pencere, döngü, kipler (galeri / yükleme / sahne / hata), girdi, --autotest
    overlay.cpp   ekranların çizimi
    theme.h       renkler, yazı biçimleri, ölçek, sayılar
    lang.h        dil: L("Türkçe", "English"), seçim user.cfg'de
    main.cpp      giriş: uygulama ya da bir sahnenin komut satırı araçları
  ui/         arayüz kiti: yuvarlak köşeli paneller, gölgeler, resimler, IBM Plex metin (OpenGL 2 + bir GLSL programı)
  core/       sahnelerin ortak parçaları: ayar dosyası (Config), resim okuma/yazma, GPU ölçümleri (NVML), ışıltı piramidi
  shared/     konak ve ekran kartı kodunun ortak başlıkları: vektörler, ton eşleme, tayf
  scenes/
    altinsaat/  sahne 1 · Altın Saat (spektral yol izleyici)
    fener/      sahne 2 · Fener (gerçek zamanlı hacimsel ışık)
    yikim/      sahne 3 · Yıkım (ekran kartında fizik çözücü)
    laboratuvar/ sahne 4 · Laboratuvar (sıvı ve tanecik fiziği, ağır çekim kayıtları)
    koy/        sahne 5 · Koy (su altı: sabit örnekli süper örnekleme, tayf tabloları, FFT yüzey, kostik hacmi)
    heykel/     sahne 6 · Heykel (geometri: fraktal mesafe kestirimi, 10.000 kat için pertürbasyon, CUDA önizleme + durunca
                biriken yol izleme)
    olcek/      sahne 7 · Ölçek (62 onluk: çapa ağacı ve hassasiyet, katman saatleri, sabit örnekli CUDA çizici, "bugün"
                olcek_bugun.h: tools/olcek_bugun.py'nin astropy + DE440s çıktısı); ikinci seçeneği Hız: olcek_hiz.* (özel
                görelilik, rota, roket, kayıt), olcek_hiz_goz.* (roketin gözü, her sıcaklıkta kara cismin rengi,
                gökyüzünün pozlama toplamları; gökyüzünün kendisi çekirdekte: eyeSky/eyeGlare, panorama seviyeleriyle;
                gök cisimleri Scale::eyeBodies ile, çekirdekte durgun çerçeve ışınıyla; galaksiler Scale::galaxyModels),
                olcek_hiz_pano.* (beş grafik panosu ve enerji gözünün açıklaması, arayüz takımıyla resmin üstüne), olcek_hiz_yan.* (yandan
                haritanın 2B katmanı: ortam noktaları, yol, roket, motor ışığı), olcek_hiz_test.cpp
                (--test olcek-hiz, --hiz kareleri)
    ayna/       sahne 9 · Ayna (analitik ızgara izleyici: ayna_geom.h üçgen ızgara ve pencere biçimi, ayna_maze.* labirent ve
                kürenin çarpışması, ayna_beams.* aynadan ışığın hüzme ağacı, ayna_kernels.* izleyici, ışık haritaları, pus,
                ayna_material.h görünüş, ayna_app.* durum ve araçlar (--test o1 o2 o3 o4 fuzz), ayna_live.cpp sahne)
    kuyu/       sahne 10 · Kuyu (sonsuz kafeste analitik izleyici: kuyu_geom.h kafes, demetlerin fırıldak düzeni, karmalar ve
                küp simetrileri, kuyu_kernels.* izleyici, tek yönlü duvar, oda içi sekme, yapının ışık tablosu, kuyu_app.*
                optik tablolar, oda türleri, çarpışma, araçlar (--test o1 o2 o3 o4 fuzz carpisma), kuyu_live.cpp sahne)
    orman/      sahne 11 · Orman (yoğunluk: açık lisanslı taramaların kopyaları, görüntü de OptiX'le; orman_assets.* glTF ve
                dokular, alfa kapsaması korunan mip'ler; orman_world.* zemin, dere, sebepli yerleşim, çarpışma diskleri;
                orman_renderer.* prototip başına GAS, kopyaların IAS'ı, fırınlar; device/orman.cu görünürlük, pişmiş ışık,
                canlı güneş, pus, su; orman_app.* durum ve araçlar (--bench, --view, --cam); orman_live.cpp sahne)
    dag/        sahne 13 · Dağ (uzak çizim mesafesi: dag_world.* gerçek yeryüzü, görünen hücreler, ufuk ve eğim katmanları; dag_near.* çevredeki
                kutupsal ağlar, kaya, korkuluk; dag_atmos.* hava tabloları; dag_renderer.* OptiX; device/dag.cu; dag_app.* araçlar: --menzil, --delik, --kararlilik; dag_live.cpp sahne)
    motor/      sahne 14 · Motor (elektrikli araba motoru: parçalar tools/motor/*.py ile ölçülerinden kurulur, assets/motor/gen'den
                okunur; motor_parts.* ağ ve kart bilgisi, motor_sequence.* söküm sırası (scenes/motor_sequence.json), motor_renderer.*
                parça başına GAS, kopyaların IAS'ı, telin bükümü için GAS güncellemesi; device/motor.cu ışık yolları, takım izleri,
                kesit, alan ve gerilme; motor_app.* araçlar: --s adım, --cut, --view, --film; motor_live.cpp sahne)
      particles.*       tanecik çözücüsü (PBF, XPBD bağlar, şekil eşleme, taneler)  surface.* sıvı yüzeyi
      lab_world.*       beş deneyin kurulumu ve adımı (kaba ya da ince)  lab_record.* ince kayıt, işçi iş parçacığı
      lab_kernels.cu    çözücü, kayıt ve çizici arası küçük çekirdekler  weapons.* gerçek yükler, balistik
      <sahne>_app.h     bir çalıştırmanın durumu (renderer, ayarlar, dünya)
      <sahne>_app.cpp   komut satırı araçları (pencere olmadan kareler, testler)
      <sahne>_live.cpp  uygulamadaki canlı sahne: app::Scene
      device/           OptiX programları; çalışma anında NVRTC ile derlenir (F5 yeniden derler)
scenes/<sahne>.cfg   sahnelerin ayarları (anahtar = değer; --set anahtar=değer ile ezilir)
assets/
  fonts/      IBM Plex Sans, Serif, Mono (SIL Open Font License, LICENSE.txt)
  gallery/    galeri resimleri, <sahne>.jpg
  deprem/     Yıkım'ın deprem kayıtları (ESM, AFAD TADAS); depoda yalnız fetch.py, kayıtları o indirir (Bayraklı elle)
docs/         Türkçe çalışma günlüğü: bu dosya, DURUM.md, sahne klasörleri (PLAN, DURUM), images/ (README görselleri)
tools/        Python araçları: EXR istatistikleri, FLIP karşılaştırması, temas tabakaları, değer etütleri
```

## Sahne sözleşmesi (`src/app/scene.h`)

| | |
| --- | --- |
| `info()` | Galerinin ve arayüzün bildiği her şey: kimlik (`--scene <id>`), numara, ad, alt başlık, bir-iki cümlelik açıklama, galerideki "Ayrıntılar" (`details`: başlık + paragraf, nasıl yapıldığı), etiketler, galeri resmi, vurgu rengi, tuş grupları (F1 yardımı bunlardan çizilir), F5 desteği. |
| `load(host, state)` | Adım adım yükleme. Her çağrı bir adım yapar, `state.label` bir sonraki adımı anlatır, `state.fraction` ilerlemedir. İşçi iş parçacığında çalışır: **OpenGL yok**, CUDA/OptiX serbest. Hata: `state.error`. |
| `frame(host, input)` | Bir kare: girdi (bu karede basılan tuşlar, basılı tuşlar, fare, tekerlek, sahnenin ekrandaki yeri, panel denetimlerine yapılanlar `events`) → sahne ilerler ve kendi resmini çizer. |
| `image(w, h)` | Karenin resmi: RGBA8, üst satır önce, ana bellekte (sahnenin kilitli belleği). Uygulama dokuya yükleyip ekrana sığdırır. |
| `status(s)` | Arayüz şeridinin içeriği: durum etiketleri (`chips`), sağ üstteki ölçümler (`metrics`), panelin denetimleri (`controls`), bir ilerleme çubuğu (ya da sonu olmayan, `progressEndless`). |
| `screenshot(host)` | F12: sahnenin kendi resmi `captures/<id>_<tarih>` (sahne 1 EXR de yazar). |
| `reload(host)` | F5 (isteğe bağlı): ayarlar ve programlar yeniden. |
| `overlay(o)` | İsteğe bağlı: sahnenin resmin üstüne arayüz takımıyla çizdikleri, resimden sonra, uygulamanın panellerinden önce. Her karede çağrılır; `o.hud` yanlışsa (H) yalnız resmin parçası olanları çizer (Hız'ın yandan roketi), grafikleri değil. `o.view` resmin yeri, `o.scale` yerleşim ölçeği, `o.panels` uygulamanın panellerinin bir önceki karedeki yerleri: grafikler onlardan uzak durur (Hız'ın sütunları aralarındaki boşluğa sığar, sığmazsa küçülür). |
| `unload()` | Ekran kartı kaynaklarını bırakır. Uygulama ardından `cudaDeviceReset` yapar: bir sahnenin unuttuğu bellek bir sonrakine geçmez. |

`Host` (uygulamanın sahneye sunduğu): bildirim (`toast`), fareyi yakalama (birinci şahıs bakış), proje kökü, ekran görüntüsü
yolu, `--set` ezmeleri.

**Uygulamanın tuşları** sahneye ulaşmaz: Esc (galeri; yardım açıkken yardımı kapatır), F1 (tuşlar), H (arayüzü gizle),
F12 (ekran görüntüsü), F5 (yeniden yükle). Sahneler bunları kullanmamalı. Galeride A ayrıntıları açar.

**Panel denetimleri (`app::Control`).** Bir sahne panelinde tıklanacak bir şey isterse onu her karede `status`'ta tarif
eder; çizmez, fareye bakmaz:

| Tür | Gösterir | Sahneye dönen olay (`ControlEvent`, `id` ile) |
| --- | --- | --- |
| `Choice` | yan yana seçenekler (`items`, seçili `active`) | `item`: tıklanan |
| `Slider` | çubuk (`value` 0..1), çentik (`mark`: varsayılan), sağında değer (`text`) | `value`: sürüklenen yer, düğme basılıyken her kare; bırakınca `released` |
| `Button` | düğme (`text`), aynı işi yapan tuş (`keys`), vurgulu (`strong`), kapalı (`enabled = false`) | tıklandı |

Bir denetimde `section` açıksa üstüne ince bir çizgi çekilir: yeni bir grup (Yıkım'da top, sonra deprem).
Uygulama başlıkları tek sütunda hizalar, satırları aynı genişliğe getirir, altına `detail` satırını yazar; üstüne
gelinince el imleci ve vurgu. Panellere (sağ üst ve sağ alt dahil) basılan fare sahneye geçmez: Yıkım'da düğmeye
tıklamak top atmaz. Durumun sahibi sahnedir: çubuğu bırakılan yere oturtmak (yuvarlamak, çentiğe yapıştırmak) onun işi,
panel bir sonraki karede sahnenin söylediğini çizer. Tıklama yerleri bir önceki karede çizilenden gelir.

**Kayan denetim tıklama almaz.** Bir seçim panelin biçimini değiştirince (panel alttan sabit, yukarı uzar) imlecin
altına başka bir denetim gelebilir. Duran imlecin altına kendiliğinden gelen denetim yarım saniye ya da fare kıpırdayana
dek tıklama almaz. Sebebi: Ölçek'te "Hız"a çift tıklamak ikinci seçeneğe geçip yerine gelen "Otomatik varış"a basıyor,
yolculuğu başlatıyordu (2560×1440'ta ikisi aynı noktada). Otomatik test bunu çift tıklamayla sınar.

## Dil: Türkçe ve İngilizce (`src/app/lang.h`)

Ekrandaki her yazı kullanıldığı yerde iki dilde yazılır: `L("Türkçe", "English")` o an seçili dildekini verir. Ayrı
bir çeviri dosyası yok: bir yazı tek dilde var olamasın diye ikisi yan yana. Seçim galeride (sağ üstte TR | EN, ya da
**L**), proje kökündeki `user.cfg`'de hatırlanır (git'e girmez), `--lang tr|en` ile de verilir. Dile bağlı olan başka iki
şey: büyük harf (`ui::setTurkishCase`: Türkçede i → İ, İngilizcede I) ve sayılar (`theme::num`, `theme::thousands`:
Türkçede ondalık virgül ve binlik nokta, İngilizcede tersi). Sahnenin `info()`'su o anki dille kurulur; dil
değişince uygulama bütün sahnelerin `info()`'sunu yeniden ister. Komut satırı araçlarının konsol çıktısı Türkçe
(ASCII) kalır; belgeler (`docs/`) Türkçe çalışma günlüğüdür, README ve gösteri rehberi iki dilde (`README.md`,
`README.tr.md`, `DEMO.md`, `GOSTERI.md`).

## Yeni bir sahne eklemek

1. `src/scenes/<id>/` klasörü: renderer'ı, `device/` altında OptiX programları, durum (`<id>_app.h`), canlı sahne
   (`<id>_live.cpp`), gerekiyorsa komut satırı araçları (`<id>_app.cpp`).
2. `<id>_live.cpp` içinde `app::Scene`'i uygula (ekrandaki her yazı `L("…", "…")` ile, iki dilde) ve sahnenin isim
   alanında üç işlev ver:
   ```cpp
   namespace <id> {
   app::SceneInfo info();
   std::unique_ptr<app::Scene> make();
   int cli(int argc, char** argv);   // komut satırı aracı yoksa registry'de nullptr
   }
   ```
3. `src/app/registry.cpp`'ye bir satır (galeri sırası buradan), `CMakeLists.txt`'ye dosyalar.
4. `scenes/<id>.cfg` (ayarlar), `assets/gallery/<id>.jpg` (16:9, en az 1920 piksel genişlik).
5. Sına: `build\pc_graphics.exe --autotest` (ya da yalnız bir sahne: `--autotest-only <id>`) galeriyi ve her sahneyi kendiliğinden dolaşır, ekranları
   `captures/arayuz/` altına yazar, kapanışta boş ekran kartı belleğini yazdırır (her turda aynı kalmalı). Betik
   panel denetimlerine kimlikleriyle tıklayabilir (`app.cpp`, adım 11-12), konumu bilmeden.

## Tasarım dili

- **Koyu, sessiz bir çerçeve, parlak resimler.** Arayüz nötr gri tonlarda; her sahne tek bir vurgu rengi getirir:
  01 altın (`#E6B566`), 02 soğuk mavi (`#86B3DA`), 03 güvenlik turuncusu (`#E5764A`), 04 deniz yeşili (`#6FC2B4`), 05 deniz mavisi (`#4FB8C8`), 06 lavanta (`#9D8CE0`), 07 gül (`#E08BAE`), 09 ayna camı (`#7FC8C2`), 11 yaprak yeşili (`#8DBF6A`). Galeri düğmesi, seçili öğe,
  seçici ve ilerleme çubukları o rengi alır.
- **Tek yazı ailesi, üç ses:** IBM Plex Serif adlar ve başlıklar, Plex Sans metin, Plex Mono sayılar ve tuş kapakları.
  Küçük başlıklar büyük harf ve harf aralıklı (Türkçe büyük harf: i → İ).
- **Cam paneller:** yarı saydam koyu dolgu, ince açık kenar, yumuşak gölge, 16-20 piksellik köşeler.
- **Yerleşim 2560×1440 için çizilir, pencereye ölçeklenir** (en küçük ölçek 0,7). Sol üst köşe boş bırakılır: orada
  RivaTuner'ın kare hızı göstergesi durur.
- **Hareket:** ekranlar 0,5-0,7 sn'de belirir; galeri seçimi kayarak geçer, resimler çapraz geçişle değişir; ayrıntılar
  paneli resmin üstüne 0,3 sn'de iner, resmin kendi yazıları o sırada çekilir; bildirimler 3 sn sonra söner.
- **Galeride iki ses:** resmin altında ne olduğu (kısa açıklama), "Ayrıntılar"da nasıl yapıldığı (teknik). Stil ya da
  esin adı açıklamada değil, gerekirse ayrıntılarda. Ayrıntılar iki sütuna yükseklikle dengelenir; sığmayan metinde
  gövde yazısı %85'e kadar küçülür (hiçbir başlık kesilmez), yine sığmazsa metin kısaltılır.
- **Yazı atlası:** IBM Plex'ten ASCII, Latin-1, Latin Genişletilmiş-A (Türkçe), Yunan harfleri (β, γ, φ, τ), tireler ve
  tırnaklar, oklar, eksi, ≈, ∞ ve üst/alt simgeler (10⁻³⁵ gibi, U+2070-209F) pişirilir (`src/ui/ui.cpp`, `kRanges`).
  Başka bir simge önce oraya eklenir; yoksa ekranda "?" çıkar. Yunan harfleri Plex Mono'da ve Serif'te yok: bir yüzün
  eksik harfi aynı kalınlıktaki Sans'tan, aynı taban çizgisinde çizilir (`fallbackOf`), Mono'da "γ 28,4" de doğru çıkar.
