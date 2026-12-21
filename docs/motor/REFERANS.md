# REFERANS · Sahne 14 "Motor" (elektrikli otomobilin çekiş motoru)

> Kaynak listesi: gerçek motorlara ve parçalarına nereden bakıldı, her kaynak ne için kullanıldı.
> Derleme: 2026-12-22. Motor bizim tasarımımızdır, hiçbir üreticinin parçası değildir. Görseller depoda yok: yalnız
> bakıldı, hiçbir çizim ya da biçim kopyalanmadı. Ölçülerimiz `tools/motor/dims.py`; alan ve gerilme hesabının
> kaynakları betiklerin içinde yazılı (`tools/motor/field.py`, `em_tables.py`, `em_prius.py`,
> `verify.py`).
>
> **İşaretler.** **[K]** kaynağın yazdığı sayı ya da bilgi kullanıldı · **[G]** fotoğrafındaki biçim, yüzey ve renge
> bakıldı.

---

## 1 · Ölçüler ve yapı: gerçek motorların ortalaması

| Kaynak | Ne için kullanıldı | Lisans |
|---|---|---|
| Drexler ve ark. (RWTH Aachen), "Advances in electric motors: a review and benchmarking of product design and manufacturing technologies", 2025: https://doi.org/10.1007/s00502-025-01331-3 | [K] 2018-2023 arası 48 çekiş motorunun sökülerek ölçülmesi. Çaplarımızın, paket boyumuzun, sac kalınlığımızın, hava aralığımızın ve tel kesitimizin gerçek motorların arasında durduğunun sınanması; sargı başlarının boyu, oluk yalıtımının taşması, kaynak öncesi soyulan uç, paketi tutan kaynak, mıknatısın tutturulması, balans, kademeli rotor | CC BY 4.0 |
| Goetz, Lizana, Rivera, "Hairpin Motors for Electromobility", 2023: https://arxiv.org/abs/2312.15830 | [K] Bugünkü firkete (hairpin) sargılı motorların oluk, kutup ve katman sayıları. [G] Şekil 17 ve 18'deki on dört gerçek motor: tacın uçtan halat gibi görünmesi, kaynak halkalarının aralığı, sac paketinin ışıklı ve koyu blokları, soğutma gömleği, faz pabuçları, yıldız barası, sıcaklık algılayıcısı | arXiv dağıtım lisansı; fotoğraflar üreticilerin |

---

## 2 · Sökülmüş motorlar (Oak Ridge Ulusal Laboratuvarı, ABD Enerji Bakanlığı)

| Kaynak | Ne için kullanıldı | Lisans |
|---|---|---|
| T. Burress, 2017 sunumu (Toyota Prius 2017): https://www.energy.gov/sites/prod/files/2017/06/f34/edt087_burress_2017_o.pdf | [K] 48 oluklu, 8 kutuplu firkete sargılı bir motorun çapları, paket boyu, tel ölçüsü. [G] kaynak tarafı ve kaplanmış uçlar, paketin sırtındaki kaynak oluğu, faz uçları, reçineyle dolu mıknatıs cepleri, rotorun dış yüzü, milin sertleştirme rengi | bakanlığın açık yayını |
| T. Burress, 2016 sunumu (BMW i3, Honda Accord 2014): https://www.energy.gov/sites/prod/files/2016/06/f32/edt006_burress_2016_o_web.pdf | [G] döküm gövde: kaburgalar, göbekler, döküm yazıları, itici izleri; spiral kanallı soğutma gömleği ve iki o-ring; arka kapakta uçlar ve resolver; balans delikleri; cıvata başlarındaki boya | bakanlığın açık yayını |
| T. Burress, 2013 sunumu (Nissan LEAF 2012): https://www.energy.gov/sites/prod/files/2014/03/f13/ape006_burress_2013_o.pdf | [K] resolverın diş ve çıkıntı sayısı (8 kutba 4 çıkıntı). [G] gövde, kapağın içi, rotor paketleri, turuncu kablo kılıfı, kaldırma mapası | bakanlığın açık yayını |

---

## 3 · Firkete teller: kıvırma, soyma, kaynak

| Kaynak | Ne için kullanıldı | Lisans |
|---|---|---|
| D'Arcangelo ve ark., 2024: https://doi.org/10.1007/s11740-023-01236-0 | [K] bizimkine çok yakın bir telde (3,87 × 2,66 mm) kaynak kubbesinin ölçülmüş boyutları, emaye kalınlığı. [G] soyulmuş uç, kubbenin üç yönden görünüşü, ısının bakırda bıraktığı renk kuşakları, emayenin bittiği basamak | CC BY 4.0 |
| Ortolani ve ark., 2025: https://doi.org/10.1007/s00170-025-15179-6 | [G] kaynak kubbesinin yüzeyi ve bakırın ısı renkleri, 1 mm ölçekli | CC BY 4.0 |
| Omlor ve ark., 2023: https://doi.org/10.1007/s40194-023-01500-y | [K] kaynakta sıçramanın nasıl sayıldığı. [G] kesilmiş ve lazerle soyulmuş uçların yüzü | CC BY 4.0 |
| Pasang ve ark., 2025: https://www.jstage.jst.go.jp/article/ijsmer/advpub/0/advpub_665/_html/-char/en | [G] altı ayrı lazerle yapılmış kubbeler yan yana, 2 mm ölçekli | okuması serbest |
| Fleischer ve ark., 2021: https://doi.org/10.1016/j.procir.2021.05.080 | [K] üretim sırası: soyma, kesme, bükme, oluğa sürme, aralama, burma, kaynak | CC BY-NC-ND 4.0 |
| Amada Weld Tech, birleştirme yöntemleri yazısı: https://amadaweldtech.com/blog/electric-motor-hairpin-welding-comparing-3-joining-technologies/ | [G] kaynaktan önce iki soyulmuş tel ucu | üreticinin sayfası, yalnız bakıldı |
| electrive, RWTH Aachen haberi, 2023: https://www.electrive.com/2023/03/10/rwth-announces-progress-researching-construction-of-hairpin-stators | [G] burulmuş, henüz kaynatılmamış uçlar | basın fotoğrafı, yalnız bakıldı |

---

## 4 · Taç, oluk yalıtımı, kaplama ve reçine

| Kaynak | Ne için kullanıldı | Lisans |
|---|---|---|
| Wikimedia Commons, BluE Nexus eAxle 150 kW: https://commons.wikimedia.org/wiki/File:BluE_Nexus_eAxle_150kW_for_FWD.jpg | [G] kesilmiş gövdenin içinde firkete stator: tacın yandan görünüşü, oluktan taşan kâğıt, reçineye gömülü kaynak ucu | CC0 · TTTNIS |
| Wikimedia Commons, BluE Nexus eAxle 80 kW: https://commons.wikimedia.org/wiki/File:BluE_Nexus_eAxle_80kW_for_RWD.jpg | [G] iç içe geçen tel başları, sac bloklarının dönüş işaretleri | CC0 · TTTNIS |
| bdtronic, kaynak uçlarının toz kaplanması: https://www.bdtronic.com/en-en/impregnation-applications/stator-coating | [G] epoksi toz kaplı uçların biçimi ve parlaklığı | üreticinin sayfası, yalnız bakıldı |
| bdtronic, stator sargıları: https://www.bdtronic.com/en-en/impregnation-applications/stator-winding | [G] çekirdeksiz sargı, bükümler, emayenin tonları | üreticinin sayfası, yalnız bakıldı |

---

## 5 · Döküm gövde

| Kaynak | Ne için kullanıldı | Lisans |
|---|---|---|
| Wikimedia Commons, basınçlı döküm şanzıman gövdesi: https://commons.wikimedia.org/wiki/File:Handtmann-metallgusswerk-pkw-getriebegehaeuse-magnesium.jpg | [G] frezelenmiş birleşme yüzü, döküm kabuğu, kaburga kenarları, itici izleri, lazerle yazılmış künye | CC BY-SA 4.0 · Handtmann01 |
| Wikimedia Commons, kullanılmış EM57 motoru: https://commons.wikimedia.org/wiki/File:EM57_motor.jpg | [G] yüksek gerilim etiketi, flanşlı su borusu, hortum kelepçesi, kaplamalı cıvatalar; eskimenin yeni bir motorda olmaması gereken izleri | CC BY-SA 4.0 · Dalathegreat |

---

## 6 · Rulman, keçe, resolver

| Kaynak | Ne için kullanıldı | Lisans |
|---|---|---|
| Wikimedia Commons, 6207 rulman: https://commons.wikimedia.org/wiki/File:1990s_ball_bearing_6207_RE17_by_Fischers_Aktien_Gesellschaft_Bielefeld_factory_Germany.jpg | [G] ön rulmanımızın boyundaki gerçek bir rulman: bileziklerin oranı, yazıların yeri | CC BY 4.0 · R. Henrik Nilsson |
| Wikimedia Commons, 6304 rulman: https://commons.wikimedia.org/wiki/File:1984_deep_groove_ball_bearing_UR_6304_made_in_Czechoslovakia_by_ZKL.jpg | [G] bilezik yüzlerindeki çapraz taşlama yayları | CC BY 4.0 · R. Henrik Nilsson |
| NSK, elektrikli araç motoru rulmanları, 2020 ve 2021: https://www.nsk.com/company/news/2020/nsk-develops-ultra-high-speed-ball-bearing-for-ev-motors/ · https://www.nsk.com/company/news/2021/nsk-develops-world-s-fastest-ball-bearing-for-ev-motors-gen-3/ | [K] bu devirde kafesin plastik taç olması. [G] kafesin biçimi | basın görseli, yalnız bakıldı |
| SKF, hibrit rulman: https://evolution.skf.com/more-power-from-smaller-motors | [G] seramik bilyalar ve bej plastik kafes | basın görseli, yalnız bakıldı |
| Wikimedia Commons, silisyum nitrür bilyalar: https://commons.wikimedia.org/wiki/File:75_MM_MILLIMETER_BORE_BEARING_WITH_SILICON_NITRIDE_BALLS_-_NARA_-_17418840.jpg | [G] seramik bilyanın rengi ve parlaklığı | kamu alanı (NASA) |
| Wikimedia Commons, mil keçesi: https://commons.wikimedia.org/wiki/File:Gufero_s_prachovkou_%28001%29.jpg · https://commons.wikimedia.org/wiki/File:Gufero_s_prachovkou_%28003%29.jpg | [G] keçenin iki yüzü, sıkma yayı, toz dudağı | CC BY-SA 3.0 · Juandev |
| Li, Liu, Ye, Huang, 2024: https://doi.org/10.3390/en17215454 | [G] sökülmüş bir resolver, cetvelin yanında: dört çıkıntılı rotor, stator | CC BY 4.0 |
| Li, Chen, Zhang, 2024: https://www.mdpi.com/2032-6653/15/5/201 | [G] resolver statorunun bobinleri ve ayar yarıkları, çıkıntılı rotor | CC BY 4.0 |

---

## 7 · Kablolar ve bağlantılar

| Kaynak | Ne için kullanıldı | Lisans |
|---|---|---|
| Wikimedia Commons, kesilmiş e-Golf tahrik birimi: https://commons.wikimedia.org/wiki/File:E-golf-engine.jpg | [G] turuncu faz soketleri, kesik kablo ucu, gövdeye dökülmüş su ceketi, plastik hortum dirseği | CC BY-SA 3.0 · Cschirp |
| Wikimedia Commons, Nissan Leaf ZE1 tahrik birimi: https://commons.wikimedia.org/wiki/File:Nissan_Leaf_ZE1_powertrain_02.jpg | [G] turuncu oluklu kablolar, barkod etiketi, kelepçeler, döküm askılar | CC0 · TTTNIS |

---

## 8 · Bulunamayanlar

- Dalgalı yayın (rulmana ön yükleme veren) ve kademeli rotorun mil üzerindeki hâlinin yakın, serbest lisanslı fotoğrafı.
- Kaynak halkalarının aralığı, kaburga kalınlığı, renk kuşaklarının boyu gibi değerler fotoğraftan, bilinen bir ölçüye
  oranlanarak okundu (yaklaşık ±%10); yazılı bir kaynakları yok.
