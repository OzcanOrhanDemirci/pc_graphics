# PLAN · Sahne 14 "Motor"

> Sahnenin görevi: elektrikli bir arabanın motorunu, sökerken ve içine bakarken, bir otomotiv mühendisinin durup
> bakacağı doğrulukta ve hiç bilmeyenin de sevineceği güzellikte göstermek.

## Özcan'ın isteği (2026-12-21/22 gecesi, birebir)

*"Bir arabadan dilediğin bir parça seç. En iyi yapabileceğin ve gösterebileceğin parçaya odaklan. [...] Bir arabanın
parçasını saf bir mühendislik ile analiz edeceğimiz bir simülasyon kur. Parçalar mouse tekerleği ile çıksın ve birleşsin.
Yakından incelenebilsin. Işıklandırma ve çok yüksek kaliteli doku önemli. [...] Hesaplandıktan sonra mouse tekerleğiyle
canlı oynayabilmeli ve analiz edilebilmeli. İşin saf mühendislik olduğunu unutma. Yapma nedenimiz benim yapay zeka ile
ağır ve sektörel mühendislik işlerini yapabildiğimi göstermek. Hedef ise BMW Mercedes gibi dev otomotiv firmalarında
çalışan bir mühendisin bile etkilenmesini sağlamak."*

Daha önce söyledikleri (7 ve 12 Aralık): *"Bir showroom ve atölye ortamı, laboratuvar gibi boş ve düşük detaylı bir
ortam"*, *"transformers gibi"*, *"Burada hiç gerçek marka ve gerçek araba iddiasında bulunmayalım"*, *"çok estetik çok iyi
görünen ile mühendislik showunun birleşimi"*, *"dayım bakınca ooo demesi"*.

## Neden bu parça

Beş aday tartıldı: ön tekerlek köşesi ve kızaran fren, turbo, helisel kilitli diferansiyel, sabit hızlı mafsal, çekiş
motoru. Motor seçildi, çünkü her biçimi bir kurala uyar (koddan birebir kurulabilir), malzemesi en zengin olandır (bakır,
500 saclık paket, döküm alüminyum, taşlanmış çelik, mıknatıs, turuncu yüksek gerilim), fiziği düzgün çözülüp
doğrulanabilir ve sektörün bugün üstünde çalıştığı iştir. Fren köşesinin zayıf halkası lastik, jant ve dövme kollardı.

## Kararlar

- **Söküm sırası gerçektir.** Önce atölye (kapaklar, rulmanlar, rotor, stator gövdeden), sonra fabrika hattı tersine
  (kaynak, büküm, saç tokaları, yalıtım, saclar). Bitmiş sargı başka hiçbir yoldan çıkmaz.
- **Işık pişmez, izlenir.** Parçalar hareket ettiği için ışık yolları her karede yeniden izlenir, DLSS Ray
  Reconstruction birleştirir. Salonun kendi ışığı açılışta bir kez hesaplanır.
- **Doku resmi yok, işleme bilgisi var.** Her yüzey nasıl yapıldığını taşır (ilerleme, uç yarıçapı, freze yolu); iz
  bakılan noktada hesaplanır ve pikselin izine göre süzülür.
- **Her sayının kaynağı yazar:** standart, bizim hesabımız, varsayım, yayımlanmış.
- **Analiz:** 2B doğrusal olmayan manyetik alan ve rotor sacının merkezkaç gerilmesi. İkisi aynı yerde buluşur: rotorun
  köprüsü. Manyetik onu istemez, merkezkaç kuvveti ister.
