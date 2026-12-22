# DURUM · Sahne 14 "Motor"

> Plan `docs/motor/PLAN.md`; ortak ölçüler ve kurallar `tools/motor/DESIGN.md` ile `tools/motor/dims.py`; fotoğraf
> kaynakları `docs/motor/REFERANS.md`.

## Özcan'ın bakacağı yer

- Açılış: `build\pc_graphics.exe --scene motor` (ilk açılış ~15 sn). İlk saniyelerde ışıktan çizgilerle bir araba görünür,
  motor onun ön aksında durur ve döner; sonra göz motora iner.
- **Fare tekerleği:** parçalarına ayırır, geri toplar (14 adım; adımın adı ve bir cümlesi altta). ← → adım adım.
- **Fare ve W A S D:** etrafında yürünür, yaklaştıkça yavaşlar. E yükselir, Q alçalır, Shift hızlandırır, sağ tık dürbün.
- **Sol tık:** ortadaki parçaya gidilir. Yakından bakılan parça tekerlekle kayarsa göz onunla gider.
- **Boşluk (ya da paneldeki Çalıştır):** motor tekerlek onu hangi hâlde bıraktıysa öyle çalışır; tekerlek o sırada da işler.
  Kapalıyken duran parçaların önden bir çeyreği kendiliğinden açılır, rotor içinde bütün döner (**X** ya da Kesit > Yok kapatır).
  Mavi ışık akım, kızıl ışık ısınan yer.
  Araba kalkar, seçilen yolda (**Y**: şehir, otoyol, yokuş, son hız, tam yük) gider; yine Boşluk frenler, motor üreteç olur,
  durunca soğur. **PgUp / PgDn:** ağır çekim (dönüş 500, titreşim 1.000 kat yavaş açılır).
- **V (ya da paneldeki Verim haritası):** hıza ve torka göre elektriğin yüzde kaçının harekete dönüştüğü; motorun noktası üstünde
  yürür, izi arkasında kalır. Düz çizgi akımın ve gerilimin sınırı, kesik çizgi ısının izin verdiği; beş yol üstünde işaretli.
  Motorun elektroniği gücü kısınca yolun istediği yerden motorun durduğu yere bir ok gider. Verim yalnız motorundur. İmleç
  serbestken (Tab) gösterdiği yerin verimi, gücü, ısısı yazılır.
- **1 2 3 4 5:** metal, manyetik alan, gerilme, sıcaklık, titreşim; kapalı motor kendiliğinden kesilir. **0:** hesapların
  doğrulaması ve varsayımları, beş sayfa. **X:** kesit (eksene dik, eksen boyunca, çeyrek, yok); yeri panelden sürülür.
- **6 (ya da Göster > Tutuş):** statorun gömleğini torka karşı tutan şey, önce ve sonra: kesit ortasından ikiye bölünür, solda
  iki vidanın ucu, sağda flanş, ikisi aynı anda ve aynı ölçüde büyütülmüş. İki anı var, düğmesi "An" (6 bir daha basınca da
  değişir): tam gazdan tam frene geçerken solda gömlek boşluğunu aşıp vurur, kalkarken her yarı kendi hızında sallanır. Tekerlek
  ya da Boşluk oradan çıkarır; yoldaki motor bu sırada bekler. Sahnedeki motor flanşlı olandır, eskisi yalnız bu görüntünün sol
  yarısındadır.
- Kartlar çalışırken "Çalışırken buna ne oluyor?" sorusunu bir cümle ve canlı sayılarla yanıtlar. **R:** başa döner.

## Nasıl çalışıyor

- Motor kendi tasarımımızdır, hiç üretilmedi. **446 parça ve 1.000 sac:** ekrandaki sayı bir parça listesinin sayacağıdır.
  Sahnenin 611 nesnesinden 162 kaynak dikişi parça sayılmaz, 5 paket içindeki saclarla sayılır (500 + 500), tek ağda duran üç
  bakır faz bağlantısı üç sayılır; hazır alınan (konnektör, resolver, kablo) vidası ve contasıyla bir parçadır.
- Parçalar `tools/motor/*.py` ile ölçülerinden kurulur, `assets/motor/gen/`'e yazılır (git'e girmez). Üçgenin yüzü nasıl
  işlendiğini taşır; izler `device/motor.cu`'nun `machine()` işlevinde bakılan noktada hesaplanır.
- Söküm sırası veri: `scenes/motor_sequence.json`. Işık, malzeme, görüntü: `scenes/motor.cfg` (F5 yeniden okur).
- Çalışan motor `tools/motor/RUNNING.md`'de anlatılır: araba, kayıplar ve ısı ağı `motor_run.cpp`'de (kartsız sınama
  `--scene motor --headless --run-test`, harita için `--map-test`), kart cümleleri `scenes/motor_running.json`'da. Titreşim için ağlar bükülmez,
  gözün ışınları parçanın kaymasına göre kaydırılır. Penceresiz arayüz sınaması: `--autotest-only motor/calis --hidden`,
  römorklu yokuş sonuna kadar `motor/yokus`, harita `motor/harita`, tutuş `motor/tutus`;
  hareket hâlinde bakmak için `--autotest-only motor/izle --hidden --step 60` (her durum bir film, `captures/film`).
- Tanıtım filmleri çekim listesinden: `--scene motor --headless --film scenes/motor_running_film.json --size 1920x1080 --out <klasör>`
  (`--film-every 60` hızlı önizleme; karelerin sayıları `sayilar.jsonl`'de).
- Kare kare verilen film: `--scene motor --headless --track <iz.json> --size 1080x1920 --out <klasör>` (`--from`, `--to` bir bölüm; `--only 0,70`
  tek tek, durulmuş kareler). İzin `words` alanı salona yazı, eğri ve çizim koyar; nesneleri `tools/motor/words.py` yazar, örneği başındadır.
  Göz onları doğrudan gördüğünde bitmiş resmin üstüne kesin kapsamayla konurlar (DLSS harfi bulandırır), önlerinde ne varsa onları örter;
  metal ve taş onları sahnenin parçası olarak yansıtır. Lambaların ışığını ve gölgesini alırlar, çevrelerine ışık vermezler.
  `ground` kanalı 1 iken göz salonun köşeleri ve zemini yerine motorun arkasında yumuşak bir ışık havuzu görür (`ground.*` ayarları); metal salonu
  yansıtmayı sürdürür. Kaidesiz, havada duran motorun dikey filmi böyle çekilir.
- Işık yolları her karede izlenir (3 örnek, 4 sekme), DLSS Ray Reconstruction birleştirir. Bükümü açılan teller iki
  anahtar biçim arasında yeniden oturtulur.

## Ölçüldü (2026-12-22, RTX 4080, 2560×1440)

| | |
|---|---|
| Kare (ışın + DLSS) | uzaktan 6-8 + 6-9 ms; sargı başına yakından 22 + 9 ms; kesitte eksene dik, eksen boyunca ve çeyrekte 12-13 + 9 ms |
| Uygulamada, boş kartta (`--autotest-only motor`) | açılış 64, toplu motor 55, alan kesiti 45, gerilme 59, hepsi ortada 59 fps. Çalışırken: kapalı (çeyreği açık) 44, sıcaklık 43, alan 41, titreşim 41, parçalara ayrılmış ve tam yükte 65. Doğrulama sayfası açıkken 48 |
| Kesitin ışınları | her ışına aynı sorular sorulur, sorusu olmayana boş bir soru (`see`, `blocked`): yalnız kendi sorusunu soran ışınlar kartın yürüttüğü gruptan kopuyor, aynı resim 24,8 ms sürüyordu; şimdi 11,5 |
| Kart belleği | uygulama açıkken kartın toplamı 5,8 GB |
| Kıpırtı (`titreme.py` tanımı: zamanda ikinci fark), göz yavaş kayarken | sargı 0,0007, rotor 0,0009 (Orman'ın DLSS'li hâli 0,0033-0,0047) |
| İnce izler | canlı kare, 258 örnekli referansla aynı yerde aynı izi gösteriyor |

Hesabın sayıları `docs/motor/dogrulama.json`, `assets/motor/gen/field.json` ve `stress.json`'da; hepsi bizim hesabımız:

- **Tepede** 500 A etkin akımla 350 Nm (119 Nm mıknatıs, 230 Nm relüktans), dalgalanma %3,7; 6.500 d/dk'da milde 229 kW (tam yük
  tezgâhında, 6.300 d/dk'da, 226), 18.000 d/dk'da 130 kW. Tam yükte sargı yirmi saniyede sınırına yaklaşır. **Durmadan** (65 °C
  su, ısı ağı): en çok 98 kW, 10.000-11.000 d/dk'da; 1.000 d/dk'ya kadar 180 Nm.
- Rotor sacında 18.000 d/dk'da en çok 332 MPa (köprüde 318); sac 420'de kalıcı uzamaya başlar (kopması 572). 1,2 kat aşırı hızda
  köprü tam o sınırda (421): pay yok. Bu, oda sıcaklığının sınırıdır; benzer saclar 120 °C'de %7-17'sini yitiriyor (Materials
  2024, 17, 1936), rotorun ısısı hesapta yok.
- **Ölçülmüş motorla kıyas (2004 Prius; Oak Ridge, 2007 düzeltmesi, kilitli rotor):** hiçbir şey ayarlanmadan tepe tork yedi
  akımda ortalama %8,9 yüksek (250 A'de %11,2), boşta gerilim %19,8 yüksek. Mıknatıs yalnız ölçülen gerilime göre ayarlanınca
  fark, artı eksi, ortalama %1,7. Kendi motorumuz da ilki gibi yanılıyorsa tepe torku 350 değil yaklaşık 320 Nm'dir: ortalama
  farkla 321, mıknatısları 0,86 güçte çözünce 323.
- Bağımsız çözücü (NGSolve) aynı anda aynı torku buluyor, 357 Nm. Malzeme ve çizim ikisinde de bizim: çözücüyü sınar, motoru
  değil.
- **Tutuş:** stator soğutma gömleğine hep sıkı geçmeydi; gömleği dönmekten iki vidanın ucu alıkoyuyordu. Tam gazdan tam frene 20
  ms'de (varsayım) geçilince gömlek 0,19 mm boşluğu aşıp vidaların her birine 3,9 kN ile, 400 kilogramlık bir ağırlık gibi
  vuruyordu (50 ms'de 270, 200 ms'de 160); kalkarken 4,5 µm sallanıyordu (sönüm varsayım). Gömleğin flanşı onu 1,9 µm'de tutuyor,
  sürtünmesi en kötü varsayımda bile tepe torkun 1,6 katını taşıyor.
- **Hafif yük:** motorun elektroniği akıma dalga katar; o dalganın dişlerde, saclarda, mıknatıslarda ve bakırda yaktığı artık alandan
  hesaplanıyor (10 kHz varsayıldı). Verim: şehir %92,3, otoyol 94,9, yokuş 95,8, son hız 92,9, tam yük 92,8. Aynı yöntem ölçülmüş Prius
  motorunun verimini 200 Nm'nin üstünde 1,0, 40 Nm'ye kadar 6,5 puan fazla buluyor; eksik kalan, 3.900 d/dk'ya kadar her hızda 1,5 Nm,
  nedeni bilinmiyor. KIT'in ölçtüğü bir motorda aynı büyüklükte bir dalga 81 W yakmış, bizimkinde 94 W yakıyor.
- **Yokuş, römorkla** (bizim seçtiğimiz sınama yükü; %10 eğimli 28 km'lik gerçek bir yol değil)**:** mıknatısların 291 W'ı
  rotordan zor çıkıyor. 80 km/sa ile 21 dakika, 2.800 metre tırmanış; sonra motorun elektroniği gücü kısar, araba 38 km/sa'e
  yumuşakça yavaşlar. Kısmasaydı mıknatıslar, belirsiz bütün ısı değerleri iyi uçlarında alınsa bile 180 °C'ye giderdi, sınır
  162; 16 kHz'le bu süre yaklaşık 1,4 kat uzardı. Şehir ve otoyol sınırdan çok uzak (mıknatıslar 81 ve 115 °C).

## Sıfırdan kurmak

`python tools/motor/build.py` parçaları kurar, alanı iki yükte ve gerilmeyi çözer; sekiz yükün hepsi
`python tools/motor/field.py --sweep` ile gelir. `MOTOR_GEN` başka bir klasöre yazdırır.

## Yabancı göz (aynı gece, sahneyi yapmayan bir akıl, mühendis gibi)

Bulduğu ağır hatalar düzeltildi: gerilme hızın karesiyle bütün olarak ölçekleniyordu (sıkı geçmenin payı büyümez),
sökümde dört yerde parça parçanın içinden geçiyordu, klemens kutusu usta sırasıyla açılmıyordu, alan ve gerilme rengi
boşluk duvarlarına da sürülüyordu. Kartların metin ve sayıları da düzeltildi.

## Ne doğrulanmadı

- Elle deneme: tekerlek, tuşlar, yürüme ve tıkla yaklaşma işletim sisteminden gönderilen girdiyle denendi, insan eliyle
  değil.
- Titreşim düzlemde çözüldü: gövdenin kendi biçimleri (ayaklar, kaburgalar, kapaklar) modelde yok, uçlara doğru sönümü
  sahnenin varsayımıdır. Statorun flanşındaki dönmesi 1.340 Hz'dedir, tam torkla kalkışta 3.350 d/dk'da geçilir, 1,7-1,9 µm.
- Tutuşun iki hâli de yalnız hesap (`tools/motor/hold.py`, 0 tuşunun beşinci sayfası): bu tutuşların ölçülmüşü bulunamadı.
- Rotorun kendi soğutması yok: uzun yokuşta ve son hızda mıknatıslar sınırına varır, güç kısılır. Bu tasarımın sonucudur, sahnede
  söylenir. Kısma kuralı bizim: sınıra on derece kala başlar, sınırda sıfıra iner; torku değil gücü keser.
- Evirici frekansı (10 kHz) varsayımdır; hafif yükteki eksik 1,5 Nm'nin nedeni bulunamadı ve hiçbir şey ona uydurulmadı.
