# DURUM · Sahne 14 "Motor"

> Plan `docs/motor/PLAN.md`; ortak ölçüler ve kurallar `tools/motor/DESIGN.md` ile `tools/motor/dims.py`; fotoğraf
> kaynakları `docs/motor/REFERANS.md`.

## Özcan'ın bakacağı yer

- Açılış: `build\pc_graphics.exe --scene motor` (ilk açılış ~15 sn). İlk saniyelerde ışıktan çizgilerle bir araba görünür,
  motor onun arka aksında durur ve döner; sonra göz motora iner.
- **Fare tekerleği:** parçalarına ayırır, geri toplar (14 adım; adımın adı ve bir cümlesi altta). ← → adım adım.
- **Fare ve W A S D:** etrafında yürünür, yaklaştıkça yavaşlar. E yükselir, Q alçalır, Shift hızlandırır, sağ tık dürbün.
- **Sol tık:** ortadaki parçaya gidilir. Yakından bakılan parça tekerlekle kayarsa göz onunla gider.
- **1 2 3:** metal, manyetik alan (motor kesilir ve çalışırken alan kesitte döner), gerilme. **4:** hesabın doğrulaması
  ve varsayımları. **X:** kesit, eksene dik ve eksen boyunca; yeri panelden sürülür.
- **Boşluk:** motoru çalıştırır, durdurur. **R:** başa döner. **Tab:** imleç.

## Nasıl çalışıyor

- Parçalar `tools/motor/*.py` ile ölçülerinden kurulur, `assets/motor/gen/`'e yazılır (git'e girmez). Üçgenin yüzü nasıl
  işlendiğini taşır; izler `device/motor.cu`'nun `machine()` işlevinde bakılan noktada hesaplanır.
- Söküm sırası veri: `scenes/motor_sequence.json`. Işık, malzeme, görüntü: `scenes/motor.cfg` (F5 yeniden okur).
- Işık yolları her karede izlenir (3 örnek, 4 sekme), DLSS Ray Reconstruction birleştirir. Bükümü açılan teller iki
  anahtar biçim arasında yeniden oturtulur.

## Ölçüldü (2026-12-22, RTX 4080, 2560×1440)

| | |
|---|---|
| Kare (ışın + DLSS) | uzaktan 5-13 + 6 ms; sargının içine yakından 31 + 6 ms; kesitte eksene dik 29 + 9 ms, eksen boyunca 21 + 9 ms |
| Uygulamada, boş kartta (`--autotest-only motor`) | açılış 58, toplu motor 43, gerilme 53, hepsi ortada 51 fps; alan kesiti 22 (kesitin ışınları azaltılmadan önce, sonrası boş kartta ölçülmedi) |
| Kart belleği | uygulama açıkken kartın toplamı 5,8 GB |
| Kıpırtı (`titreme.py` tanımı: zamanda ikinci fark), göz yavaş kayarken | sargı 0,0007, rotor 0,0009 (Orman'ın DLSS'li hâli 0,0033-0,0047) |
| İnce izler | canlı kare, 258 örnekli referansla aynı yerde aynı izi gösteriyor |

Hesabın sayıları `docs/motor/dogrulama.json`, `assets/motor/gen/field.json` ve `stress.json`'da; hepsi bizim hesabımız:

- 500 A'de 350 Nm (119 Nm mıknatıs, 230 Nm relüktans), dalgalanma %3,7; 6.300 d/dk'da 230 kW, 18.000 d/dk'da 130 kW.
- Rotor sacında 18.000 d/dk'da en çok 332 MPa (köprüde 318); çeliğin en düşük akma sınırı 420. 1,2 kat aşırı hızda 420,5: sınırı kıl payı aşar, pay yok.
- **Ölçülmüş motorla kıyas (2004 Prius, Oak Ridge):** hiçbir şey ayarlanmadan tepe tork yedi akımda ortalama %8,9
  yüksek (250 A'de %11,2), boşta gerilim %19,8 yüksek. Mıknatıs yalnız ölçülen gerilime göre ayarlanınca aşağı yukarı ortalama fark %1,7.
- Bağımsız çözücü (NGSolve) aynı anda 356,61 Nm, bizimki 356,62. Malzeme ve çizim ikisinde de bizim: çözücüyü sınar.

## Sıfırdan kurmak

`python tools/motor/build.py` parçaları kurar, alanı iki yükte ve gerilmeyi çözer; sekiz yükün hepsi
`python tools/motor/field.py --sweep` ile gelir. `MOTOR_GEN` başka bir klasöre yazdırır.

## Yabancı göz (aynı gece, sahneyi yapmayan bir akıl, mühendis gibi)

Bulduğu ağır hatalar düzeltildi: gerilme hızın karesiyle bütün olarak ölçekleniyordu (sıkı geçmenin payı büyümez),
sökümde dört yerde parça parçanın içinden geçiyordu, klemens kutusu usta sırasıyla açılmıyordu, alan ve gerilme rengi
boşluk duvarlarına da sürülüyordu. Kartların metin ve sayıları da düzeltildi.

## Ne doğrulanmadı

- Kesitin yeni kare hızı boş kartta.
- Elle deneme: tekerlek, tuşlar, yürüme ve tıkla yaklaşma işletim sisteminden gönderilen girdiyle denendi, insan eliyle
  değil.
- Sahnedeki güç hava aralığındaki torktan gelir, kayıplar düşülmeden. Kayıplar ayrıca hesaplandı (`field_tables.json`,
  `losses`; demir üreticinin tablosundan, bakırın alternatif akım kaybı ders kitabı formülüyle, 1,3 işleme katsayısı
  varsayım) ama sahnede gösterilmiyor: mıknatıs girdap akımları, rulman, keçe, hava sürtünmesi ve evirici dalgası içinde
  değil, bu yüzden motorun verimi diye sunulmaz.
