# ORB ve Intraday Momentum: Akademik Literatür Taraması (İşlem Maliyeti Sonrası Kanıt Odaklı)

> paper-scout agent'ının ilk (smoke-test) koşusunun çıktısı, 2026-07-12.
> Sorgu: "ORB ve intraday momentum — futures/hisse, maliyet sonrası hayatta
> kalan yayınlanmış kanıt var mı?" Her künye canlı URL'de doğrulandı; sayılar
> makalelerin kendi metinlerinden.

## Özet: Literatür gerçekte ne söylüyor?

Hakemli literatürdeki en sağlam bulgu ORB'nin kendisi değil, **"market intraday momentum"** örüntüsü (günün ilk bölümünün getirisi son 30 dakikayı öngörüyor): Journal of Financial Economics'te iki makale bunu SPY'da (1993–2013) ve 60'tan fazla vadeli işlem piyasasında (1974–2020) belgeliyor. Ancak maliyet sonrası kanıt dar: Gao ve diğ. spread düşüldükten sonra yılda ~%4,5 getiri raporluyor (komisyon yok sayılarak), Baltussen ve diğ. ise maliyetleri hiç düşmüyor ve stratejinin "birçok yatırımcı için istismar edilemeyebileceğini" açıkça yazıyor. **ORB özelinde hakemli kanıt incecik** — küçük bir Finance Research Letters makalesi (ham petrol, maliyet analizi özette yok) ve bir IEEE Access makalesi (5 endeks vadelisi, maliyet yok); en parlak ORB sayıları hakemsiz practitioner çalışma kâğıtlarından (Zarattini ve diğ.) geliyor ve kendi bulguları bile jenerik ORB'nin endeksin **altında** kaldığını, tüm kârın "Stocks in Play" filtresinden geldiğini gösteriyor. Madalyonun öbür yüzünde bağımsız şüpheci testler net: 7.846 intraday teknik kural içinde data-snooping düzeltmesi sonrası kârlı olan **sıfır** (Marshall ve diğ. 2008), MNQ vadelisinde ORB dahil 14 sinyal ailesinden gerçekçi maliyet sonrası hayatta kalan **sıfır** (Mesfin 2026). Dürüst cevap: **perakende maliyet seviyesinde, hakemli, maliyet-sonrası sağlam ORB kanıtı yok**; intraday momentum gerçek bir örüntü ama ancak tick-altı maliyetle işlem yapan oyuncular için marjinal yaşıyor ve ABD dışı replikasyonları zayıf (Avustralya: yok; APAC: karışık).

---

## A. Intraday momentum — hakemli, en güçlü kanıt

### 1. Gao, Han, Li & Zhou (2018) — "Market Intraday Momentum"
- **Künye:** Journal of Financial Economics 129(2), 394–414. Hakemli. [Ücretsiz PDF (yazar kopyası)](https://assets.super.so/e46b77e7-ee08-445e-b43f-4ffd88ae0a0e/files/ee7dac49-530b-4950-b5d0-e0b5eee08f2e.pdf) · [ScienceDirect (paywall)](https://www.sciencedirect.com/science/article/abs/pii/S0304405X18301351) · SSRN id 2440866
- **Veri:** SPY (S&P 500 ETF), TAQ, 1 Şubat 1993 – 31 Aralık 2013, yarım saatlik getiriler.
- **Mekanik:** İlk yarım saatin getirisi (önceki kapanıştan itibaren) son yarım saatin getirisini pozitif öngörüyor; timing stratejisi ilk yarım saatin işaretine göre son yarım saatte long/short.
- **Sonuç (makalenin kendi sayıları):** Timing stratejisi yılda ortalama %6,67, std %6,19, **Sharpe 1,08** (günlük al-tut: %6,04, std %20,57, Sharpe 0,29). Yüksek volatilite günlerinde birleşik öngörücülerin R²'si %3,3'e çıkıyor. Mean-variance yatırımcı için sertifika-eşdeğeri kazanç %6,02/yıl.
- **Maliyet:** Bid-ask spread'i dahil ediyorlar (2001 ondalıklaşma sonrası): getiri %6,93'ten **%4,46/yıl'a** düşüyor ama "intraday momentum kârı işlem maliyetlerinden sağ çıkıyor" diyorlar. **Komisyon bileşenini açıkça yok sayıyorlar** (ucuz broker argümanıyla).
- **Sağlamlık:** Makale sonucun "örneklem dışında da istatistiksel ve ekonomik olarak anlamlı" olduğunu; 10 diğer aktif ETF'de ve S&P 500 vadelisinde de geçerli olduğunu raporluyor.
- **Yayın sonrası akıbet:** Vadeli işlemlerde Baltussen ve diğ. (2021) tarafından doğrulandı; Avustralya'da **bulunamadı** (aşağıda 5), APAC'ta karışık ve COVID döneminde zayıflamış (aşağıda 4).
- **Alaka:** Soruya en yakın "hakemli + maliyet tablosu olan" pozitif kanıt; ama bu bir gün-sonu timing örüntüsü, klasik açılış ORB'si değil.

### 2. Baltussen, Da, Lammers & Martens (2021) — "Hedging Demand and Market Intraday Momentum"
- **Künye:** Journal of Financial Economics 142(1), 377–403. Hakemli. [Ücretsiz PDF (Notre Dame)](https://academicweb.nd.edu/~zda/intramom.pdf) · [SSRN](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=3760365)
- **Veri:** Hisse endeksi, tahvil, emtia, döviz üzerine **60'tan fazla vadeli işlem**, 1974–2020, gün içi getiriler.
- **Mekanik:** Kapanıştan önceki son 30 dakikanın getirisi, günün geri kalanının (önceki kapanış → son 30 dk) getirisiyle pozitif öngörülüyor; etki sonraki günlerde tersine dönüyor. Mekanizma: opsiyon ve kaldıraçlı ETF piyasa yapıcılarının **gama hedge talebi** — ekonomik motivasyonu olan ender intraday anomalilerden.
- **Sonuç:** Timing stratejileri varlık sınıfı düzeyinde **yıllıklandırılmış Sharpe 0,87–1,73**, isabet oranları 0,50'nin üzerinde.
- **Maliyet (kritik):** Makalenin kendi ifadesi: *"Note that we do not consider transaction costs… the strategy as presented might not be exploitable to many investors after accounting for transaction costs."* Tek teselli: S&P 500 vadelisinde **1 tick maliyet varsayımıyla net Sharpe hâlâ pozitif** (gelişmiş oyuncular için).
- **Alaka:** Vadeli piyasalarda intraday momentumun en geniş ve mekanizma-temelli kanıtı; ama brüt sonuç — perakende maliyetiyle genelleme yapılamaz.

### 3. Li, Sakkas & Urquhart (2022) — "Intraday Time Series Momentum: Global Evidence"
- **Künye:** Journal of Financial Markets 57, 100619. Hakemli. [Ücretsiz kabul edilmiş sürüm (Reading)](https://centaur.reading.ac.uk/95566/1/Accepted-Version.pdf) · [ScienceDirect (paywall)](https://www.sciencedirect.com/science/article/abs/pii/S138641812100001X)
- **Veri:** 16 gelişmiş ülkenin **nakit hisse endeksleri** (1 dakikalık veri, USD'ye çevrilmiş), 4 Ekim 2005 – 29 Aralık 2017.
- **Sonuç:** ITSM 16 piyasanın 12'sinde anlamlı; küresel eşit-ağırlıklı portföyün Sharpe'ı türe göre **1,26–1,77**, değer-ağırlıklının 1,12–1,63; ülke portföylerinin 18'inden 11'inde Sharpe > 1. Örneklem-dışı testler mevcut. Etki düşük likidite / yüksek volatilite dönemlerinde daha güçlü.
- **Maliyet (kritik):** Metinde strateji düzeyinde **hiçbir işlem maliyeti analizi yok**; üstelik nakit endeksler doğrudan işlem göremez — tamamen brüt, akademik kanıt.
- **Alaka:** Örüntünün küresel varlığını gösteriyor; işlem edilebilirliğini göstermiyor.

### 4. Limkriangkrai, Chai & Zheng (2023) — "Market Intraday Momentum: APAC Evidence"
- **Künye:** Pacific-Basin Finance Journal 80, 102086. Hakemli. [IDEAS/RePEc kaydı](https://ideas.repec.org/a/eee/pacfin/v80y2023ics0927538x2300152x.html) · ScienceDirect paywall
- **Veri/Sonuç:** APAC ETF'leri: etki esas olarak **Çin ve Japonya'da** var; Kore'de zayıf; **Hong Kong ve Singapur'da yok**. Volatilite hacimden daha belirleyici. **COVID döneminde etki zayıflamış.**
- **Alaka:** ABD bulgusunun evrensel olmadığının, koşullara bağlı ve kırılgan olduğunun hakemli kanıtı — McLean–Pontiff tarzı "yayın sonrası çürüme" beklentisiyle uyumlu.

### 5. Ho, Lv & Schultz (2021) — "Market Intraday Momentum in Australia"
- **Künye:** Pacific-Basin Finance Journal 65, 101499. Hakemli. [IDEAS/RePEc kaydı](https://ideas.repec.org/a/eee/pacfin/v65y2021ics0927538x21000068.html)
- **Sonuç:** ABD verisinde Gao ve diğ. bulgusunu replike ediyorlar; Avustralya analizi ise "istatistiksel olarak anlamlı sonuç vermiyor" — **negatif replikasyon**. Açıklama olarak düşük günlük işlem sayısı öne sürülüyor.
- **Alaka:** Doğrudan bir başarısız replikasyon; etkinin piyasa mikro-yapısına bağımlılığını gösteriyor.

---

## B. ORB'ye özgü hakemli/yarı-hakemli kanıt

### 6. Holmberg, Lönnbark & Lundström (2013) — "Assessing the Profitability of Intraday Opening Range Breakout Strategies"
- **Künye:** Finance Research Letters 10(1), 27–33. Hakemli. [EconPapers kaydı](https://econpapers.repec.org/article/eeefinlet/v_3a10_3ay_3a2013_3ai_3a1_3ap_3a27-33.htm) · [ScienceDirect (paywall)](https://www.sciencedirect.com/science/article/abs/pii/S1544612312000438)
- **Veri:** ABD ham petrol vadelileri.
- **Sonuç:** ORB getirileri "sıfırdan anlamlı derecede yüksek" ve isabet oranı adil oyuna göre artmış.
- **Maliyet:** Özette işlem maliyeti muamelesi **yok** — brüt kabul edilmeli.
- **Alaka:** ORB üzerine bilinen tek "gerçek dergi" makalesi; kısa, tek piyasa, maliyetsiz — kanıt gücü sınırlı.

### 7. Lundström (2013, rev. 2017) — "Day Trading Returns across Volatility States" (çalışma kâğıdı)
- **Künye:** Umeå Economic Studies No. 861. Hakemsiz WP. [EconPapers kaydı](https://econpapers.repec.org/paper/hhsumnees/0861.htm)
- **Veri/Sonuç:** Ham petrol ve S&P 500 vadelilerinde ORB; en yüksek ve en düşük volatilite durumları arasında günlük getiri farkı ham petrolde **~200 baz puan**, S&P 500'de **~150 baz puan**. Yazarın sonucu: gün içi ticaretin başarısı büyük ölçüde dayanak varlığın volatilitesine bağlı.
- **Alaka:** ORB "kenarının" koşulsuz değil, volatilite rejimine bağlı olduğunun kanıtı — düşük volatilite ortamında ORB çalıştırmak beklenen değeri öldürüyor.

### 8. Tsai, Wu, Syu, Lei, Wu, Ho & Wang (2019) — "Timely Opening Range Breakout on Index Futures Markets"
- **Künye:** IEEE Access 7, 32061–32071, DOI 10.1109/ACCESS.2019.2899177. Hakemli ama IEEE Access bir mega-dergi (hakemlik standardı finans dergilerinden hafif). [Semantic Scholar kaydı](https://api.semanticscholar.org/graph/v1/paper/DOI:10.1109/access.2019.2899177?fields=title,authors,year,venue,abstract) · [DOI](https://doi.org/10.1109/ACCESS.2019.2899177)
- **Veri:** DJIA, S&P 500, NASDAQ, HSI ve TAIEX endeks vadelileri, 1 dakikalık veri, 2003–2013.
- **Sonuç (özetin kendi sayıları):** "Beş piyasanın tümünde p-değeri %3'ün altında, yıllık %8'in üzerinde getiri"; en iyisi TAIEX'te **%20,28/yıl**. TORB sinyallerinin kurumsal (özellikle yabancı kurum) akış yönüyle örtüştüğünü buluyorlar.
- **Maliyet:** Özette işlem maliyetinden söz **yok**; sonuçlar brüt kabul edilmeli. Örneklem 2013'te bitiyor — 13 yıllık eski veri.

---

## C. Practitioner çalışma kâğıtları (hakemsiz — pazarlama iskontosuyla okunmalı)

### 9. Zarattini, Barbon & Aziz (2024) — "A Profitable Day Trading Strategy for the U.S. Equity Market"
- **Künye:** SSRN WP 4729284, ilk sürüm 16 Şubat 2024. Hakemsiz. [Ücretsiz PDF (Concretum)](https://concretumgroup.com/wp-content/uploads/2026/02/A-Profitable-Day-Trading-Strategy-For-The-U.S.-Equity-Market.pdf) · [SSRN](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=4729284)
- **Veri:** 7.000+ ABD hissesi, 1 Ocak 2016 – 31 Aralık 2023, 5 dakikalık ORB.
- **En önemli bulgu (kendi metinlerinden):** ORB **tüm hisselere** uygulandığında yıllık sadece %3,2 getiri, Sharpe 0,48 — S&P 500'ün (Sharpe 0,78) **altında**. Kârın tamamı filtreden geliyor: ilk 5 dakikadaki göreli hacimle seçilen ilk 20 "Stocks in Play" portföyü net +%1.600 toplam, **Sharpe 2,81**, yıllık alfa %36.
- **Maliyet:** Komisyon $0,0035/hisse (IBKR Pro). Metinde **slippage modellemesi yok** — düşük likiditeli, haber açığı vermiş hisselerde asıl maliyet slippage'dır; ciddi iyimserlik kaynağı.
- **Alaka:** Literatürdeki en dürüst practitioner bulgusu aslında şu: **jenerik ORB kenar değildir**; kenar (varsa) olağandışı hacim/haber filtresindedir.

### 10. Zarattini & Aziz (2023, sür. Eylül 2025) — "Can Day Trading Really Be Profitable?"
- **Künye:** SSRN WP 4416622. Hakemsiz. [Ücretsiz PDF (Concretum)](https://concretumgroup.com/wp-content/uploads/2026/02/Can-Day-Trading-Really-Be-Profitable.pdf) · [SSRN](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=4416622)
- **Veri:** QQQ 5-dk ORB, 1 Ocak 2016 – 17 Şubat 2023; $25k başlangıç, 4x kaldıraç, işlem başına %1 risk.
- **Sonuç:** Komisyon sonrası yıllık **alfa %33**; TQQQ uygulaması toplam **+%1.484** (aynı dönem QQQ: +%169).
- **Maliyet:** Komisyon $0,0005/hisse; metinden aynen: *"We assumed no slippage in fills."* Stop emirlerinin gerçek hayatta tam fiyattan dolduğu varsayımı sonuçları şişirir.
- **Alaka:** Çok alıntılanan bir sonuç ama hakemsiz, slippage'sız ve 7 yıllık tek enstrüman örneklemi; bağımsız doğrulaması yok.

### 11. Zarattini, Aziz & Barbon (2024, sür. Eylül 2025) — "Beat the Market: An Effective Intraday Momentum Strategy for SPY"
- **Künye:** SSRN WP 4824172 / Swiss Finance Institute WP N°24-97. Hakemsiz. [Ücretsiz PDF (Concretum)](https://concretumgroup.com/wp-content/uploads/2026/02/Beat-the-Market.pdf) · [SFI sayfası](https://www.sfi.ch/en/publications/n-24-97-beat-the-market-an-effective-intraday-momentum-strategy-for-s-p500-etf-spy) · [SSRN](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=4824172)
- **Veri:** SPY, 2007 – 2024 başı; "Noise Area" kırılımı + VWAP + dinamik trailing stop.
- **Sonuç:** Net toplam **+%1.985**, yıllık %19,6, volatilite %14,3, **Sharpe 1,33**, isabet %43. VIX yükseldikçe Sharpe artıyor (VIX>40'ta ~3,5).
- **Maliyet:** Komisyon $0,0035/hisse + **slippage $0,001/hisse** — üç Zarattini makalesi içinde maliyet muamelesi en ciddisi.
- **Dikkat:** Temel sürümün Sharpe'ı 0,61; 1,33'e iteratif rafinasyonla ulaşılıyor — aynı örneklem üzerinde yapılan bu iyileştirmeler in-sample seçim riski taşır. Hakemsiz.

---

## D. Şüpheci kanıt ve temel oranlar

### 12. Marshall, Cahan & Cahan (2008) — "Does Intraday Technical Analysis in the U.S. Equity Market Have Value?"
- **Künye:** Journal of Empirical Finance 15(2), 199–210. Hakemli. [EconPapers kaydı](https://econpapers.repec.org/RePEc:eee:empfin:v:15:y:2008:i:2:p:199-210) · [ScienceDirect (paywall)](https://www.sciencedirect.com/science/article/abs/pii/S0927539807000588)
- **Sonuç:** **7.846** popüler intraday teknik kuralın tamamı, data-snooping düzeltmesi (bootstrap) sonrası **kârsız**. Gün içi ufukta piyasa etkinsizliğine kanıt yok.
- **Alaka:** ORB tipi kural aileleri için doğrudan geçerli temel oran: tekil parlak backtestler çoklu-test düzeltmesinden geçemiyor.

### 13. Mesfin (2026) — "Structural Limits of OHLCV-Based Intraday Signals in MNQ Futures"
- **Künye:** arXiv preprint (5 Mayıs 2026), hakemsiz, tek yazar. [arXiv](https://arxiv.org/abs/2605.04004)
- **Veri:** Micro E-mini Nasdaq (MNQ), 947 işlem günü 5-dk bar, 2021–2025.
- **Sonuç (özetten aynen):** ORB, gap, hacim, likidite avı dahil 14 sinyal ailesi; walk-forward + t≥2 + N≥30 + 2 puanlık gidiş-dönüş maliyeti sonrası pozitif net getiri kriterlerinin **hiçbirini aynı anda geçen sinyal yok**. Brüt kenar işlem başına **0,07–1,50 puan** — maliyeti karşılamıyor. En iyi tekil sinyal (T=3,23, +14,52 puan) N=22'de kalıp örneklem kriterinden eleniyor.
- **Alaka:** Soruya en doğrudan cevap veren güncel çalışma: perakende-erişimli futures'ta ORB, maliyet sonrası ölü. (Preprint ve tek yazarlı olduğu notuyla.)

### 14. Park & Irwin (2007) — "What Do We Know About the Profitability of Technical Analysis?"
- **Künye:** Journal of Economic Surveys 21(4), 786–826. Hakemli literatür taraması. [IDEAS/RePEc](https://ideas.repec.org/a/bla/jecsur/v21y2007i4p786-826.html) · [Wiley (paywall)](https://onlinelibrary.wiley.com/doi/abs/10.1111/j.1467-6419.2007.00519.x)
- **Sonuç:** 95 modern çalışmadan 56'sı pozitif, 20'si negatif, 19'u karışık; teknik kurallar "en azından 1990'ların başına kadar" kârlıydı; ama çalışmaların çoğu data snooping, ex-post kural seçimi ve **maliyet tahmini sorunlarıyla** malul.
- **Alaka:** Vadeli piyasalardaki breakout-tipi kuralların tarihsel kârlılığının 1990'lardan sonra buharlaştığı yönündeki genel bulgunun standart referansı.

### 15. Chague, De-Losso & Giovannetti (2020) — "Day Trading for a Living?"
- **Künye:** FGV EESP WP 525 (hakemsiz WP, çok alıntılanmış). [IDEAS/RePEc](https://ideas.repec.org/p/fgv/eesptd/525.html) · [SSRN](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=3423101)
- **Veri/Sonuç (özetten aynen):** Brezilya hisse vadelileri, 2013–2015'te başlayıp 300+ gün devam eden tüm bireysel day-trader'lar: **%97'si zarar**; yalnızca %0,4'ü banka gişecisinden fazla ($54/gün) kazanıyor; en iyi kişi günde $310 kazanırken standart sapması $2.560. Öğrenme etkisi yok.
- **Alaka:** Strateji değil trader evreni kanıtı; ama ORB'nin pazarlandığı perakende segmentin gerçekleşen sonuç dağılımını gösteriyor.

---

## Değerlendirme: maliyet sonrası ne kalıyor?

| Kanıt katmanı | Maliyet sonrası durum |
|---|---|
| Intraday momentum, SPY (Gao 2018, hakemli) | Spread sonrası ~%4,5/yıl, komisyonsuz varsayım; düşük vol ortamında marjinal |
| Intraday momentum, 60+ futures (Baltussen 2021, hakemli) | Brüt Sharpe 0,87–1,73; maliyet düşülmemiş; yalnızca 1-tick maliyetli oyuncu için pozitif |
| ORB, ham petrol (Holmberg 2013, hakemli) | Maliyet analizi yok — brüt |
| ORB, endeks vadelileri (Tsai 2019, IEEE) | Maliyet analizi özette yok — brüt, örneklem 2013'te bitiyor |
| ORB, QQQ/hisseler (Zarattini WP'leri) | "Net" ama slippage ya yok ya minimal; hakemsiz; jenerik ORB kendi testlerinde bile endeks altı |
| Bağımsız falsifikasyon (Marshall 2008; Mesfin 2026) | Hiçbir intraday kural/sinyal gerçekçi maliyet + çoklu-test sonrası yaşamıyor |

McLean & Pontiff (2016) temel oranını da üstüne koyun (anomali getirileri örneklem sonrası ~%26 düşer, yayın sonrası yarıdan fazla): ORB gibi 1990'dan beri (Crabel) herkesçe bilinen bir kural için 2016–2023 backtest parlaklığının canlıda tekrarlanması olasılığı düşüktür. Not: bu repo'nun kendi ölçümleri de (paper bot ORB denemesi) Mesfin 2026 ile aynı sonuca varmıştı — bağımsız olarak tutarlı.

## Doğrulanamayan ipuçları (canlı linkle açılamadı — teyitsiz)

- **Crabel, T. (1990), "Day Trading with Short Term Price Patterns and Opening Range Breakout"** — ORB'nin kaynağı; kitap, akademik link yok. Practitioner klasiği olarak anılır.
- **Park & Zhao, "Inelastic Hedging Demand and Intraday Momentum"** — Baltussen mekanizmasını genişleten konferans makalesi görünümünde; [NFA portal linki](https://portal.northernfinanceassociation.org/viewp.php?n=2240183764) aramada çıktı ama sayfa açılıp doğrulanmadı.
- **Wang & Gangwar (SSRN 5198458), NSE intraday breakout** ve **Pineda (SSRN 6745958), QQQ ORB retest anatomisi** — SSRN erişimi engellendiği için açılamadı; kanıt gücü bilinmiyor.

## Önerilen takip sorguları

1. `"intraday momentum" bitcoin OR "crypto" "last half hour" funding` — son-30-dk örüntüsünün kripto perp'lerde test edilip edilmediği.
2. `"gamma exposure" OR "0DTE" "intraday momentum" 2024..2026` — Baltussen mekanizmasının 0DTE opsiyon patlaması sonrası hâlâ çalışıp çalışmadığı.
3. `"stocks in play" "relative volume" replication day trading` — Zarattini hisse sonucunun bağımsız (tercihen hakemli) replikasyonu var mı; asıl iddia ORB değil, o filtre.
