# Order Flow Tabanlı Stratejiler — Akademik Literatür Taraması

> paper-scout koşusu, 2026-07-12. Sorgu: "order flow strategy" (OFI, trade/order
> book imbalance — futures, kripto perp, hisse; maliyet sonrası kanıt +
> perakende 1s–15m bar uygulanabilirliği). Künyeler canlı URL'de doğrulandı.

## Sonuç (özet)

Order flow imbalance (OFI) / order book imbalance, mikroyapı literatürünün en sağlam bulgularından biri: eşanlı fiyat değişimini doğrusal ve yüksek R² ile açıklıyor ve gelecek getiriyi **saniyeler mertebesinde** istatistiksel olarak öngörüyor. Ancak **işlem maliyeti sonrası, perakende erişimli frekansta (1s–15dk bar) hayatta kalan yayınlanmış kanıt pratikte yok**: öngörü gücü saniyeler içinde sönüyor (E-mini'de ~1 saniye), hisse tarafında 5–60 dk ufkundaki imbalance öngörüsünün maliyet sonrası kârlı olmadığı bizzat Chordia–Roll–Subrahmanyam tarafından raporlanmış, kripto perp'te en güncel çalışma (Binance, 1s veri) sonuçlarını brüt raporlayıp gerçek uygulamada gecikme/kuyruk pozisyonu sorunlarını açıkça kabul ediyor. Literatürün net mesajı: bu sinyal bir **maker/HFT kenarı** (pasif emir konumlandırma, adverse selection'dan kaçınma, execution iyileştirme) — bar bazlı taker stratejisi değil. Perakende bağlamda dürüst kullanım alanı: bağımsız alfa değil, **teyit/filtre özelliği ve execution iyileştirme**.

---

## Makaleler (alaka/güç sırasına göre)

### 1. Bieganowski & Ślepaczuk (2026) — "Explainable Patterns in Cryptocurrency Microstructure"
- **Künye:** arXiv preprint (hakemsiz). Ücretsiz PDF: https://arxiv.org/abs/2602.00776
- **Veri:** Binance Futures perpetual (BTC, LTC, ETC, ENJ, ROSE), 1 Oca 2022 – 12 Eki 2025, **1 saniyelik** frekans.
- **Mekanik:** OFI, spread, adverse selection vb. özelliklerle **3 saniyelik** mid-price getiri tahmini; taker ve maker (kuyruk önceliği simülasyonlu) backtest.
- **Sonuç (BRÜT):** Taker BTC: yıllık %13, IR 0.25, MDD %29. Taker ROSE: %700, IR 5.28, MDD %43. Maker BTC: %293, IR 5.47, MDD %38. Anlamlılık (p<0.05) **yalnızca likit olmayan altcoin'lerin taker stratejilerinde**.
- **Maliyet:** Fee-sonrası tablolar metinde yok; yazarların kendi uyarısı: "Real-world execution is subject to latency, network jitter, and queue position dynamics, which are notoriously difficult to simulate accurately."
- **Alaka:** Repo'nun evrenine birebir (Binance perp). Ama 1s→3s ufku perakende gecikmesiyle taker olarak erişilemez; "anlamlı" sonuçlar tam da kapasitesi en düşük yerde.

### 2. Chordia, Roll & Subrahmanyam (2005) — "Evidence on the Speed of Convergence to Market Efficiency"
- **Künye:** Journal of Financial Economics 76, 271–292 (hakemli). Ücretsiz WP PDF: https://www.anderson.ucla.edu/documents/areas/fac/finance/17-01.pdf · SSRN: https://papers.ssrn.com/sol3/papers.cfm?abstract_id=600121
- **Veri:** NYSE aktif hisseler, gün içi 5–60 dk aralıklar.
- **Sonuç:** İmbalance öngörüsü var ama **yalnızca kısa ufuklarda ve 30 dk içinde büyük ölçüde temizleniyor**.
- **Maliyet (makalenin kendi cümlesi):** "the returns may not be substantial after accounting for transaction costs, given the frequency of trading that would accompany any practical trading rule."
- **Alaka:** 5–15 dk bar frekansı için **doğrudan cevap**: istatistiksel öngörü gerçek, maliyet sonrası strateji yok — 1996 verisinde bile; piyasa o zamandan beri hızlandı.

### 3. Chordia & Subrahmanyam (2004) — "Order Imbalance and Individual Stock Returns"
- **Künye:** Journal of Financial Economics 72, 485–518 (hakemli). Ücretsiz WP PDF: https://www.anderson.ucla.edu/documents/areas/fac/finance/36-00.pdf · SSRN: https://papers.ssrn.com/sol3/papers.cfm?abstract_id=354122
- **Veri:** ABD hisseleri, **günlük** imbalance (TAQ).
- **Sonuç:** İmbalance stratejisi getirileri anlamlı ama ılımlı; spread hesaba katılmış; makalenin ifadesi: kâr payı "yalnızca düşük maliyetli profesyonel yatırımcılar için".
- **Alaka:** Trade imbalance sinyalinin maliyet sonrası kaderinin hakemli klasik referansı: kenar var ama perakende maliyetinde değil.

### 4. Kearns, Kulesza & Nevmyvaka (2010) — "Empirical Limitations on High Frequency Trading Profitability"
- **Künye:** arXiv (sonradan Journal of Trading): https://arxiv.org/abs/1007.2593
- **Mekanik:** "Her şeyi bilen" agresif trader'ın piyasa emirleriyle kısa ufukta kazanabileceği **maksimum** kâr — tüm agresif HFT stratejilerinin üst sınırı.
- **Sonuç:** Üst sınır "surprisingly modest" — mükemmel öngörüyle bile agresif taraftaki kâr havuzu küçük.

### 5. Cont, Kukanov & Stoikov (2014) — "The Price Impact of Order Book Events"
- **Künye:** Journal of Financial Econometrics 12(1), 47–88 (hakemli). Ücretsiz arXiv: https://arxiv.org/abs/1011.6402
- **Sonuç:** OFI tanımını literatüre sokan makale — en iyi bid/ask dengesizliği ile **eşanlı** fiyat değişimi arasında doğrusal ilişki; hacimden daha iyi açıklayıcı.
- **Dikkat:** Eşanlı açıklama ≠ tradable öngörü (yaygın yanlış okuma).

### 6. Gould & Bonart (2016) — "Queue Imbalance as a One-Tick-Ahead Price Predictor"
- **Künye:** Market Microstructure and Liquidity 2(2) (hakemli, paywalled: https://www.worldscientific.com/doi/10.1142/S2382626616500064). Ücretsiz arXiv: https://arxiv.org/abs/1512.03492
- **Sonuç:** Kuyruk dengesizliği bir sonraki mid-price hareketini güçlü öngörüyor — ama ufuk **tek tık**; tanımı gereği yalnızca kuyruğun başındaki maker'a değer üretir.

### 7. Cont, Cucuringu & Zhang (2023) — "Cross-Impact of Order Flow Imbalance in Equity Markets"
- **Künye:** Quantitative Finance 23(10). Ücretsiz arXiv: https://arxiv.org/abs/2112.13213
- **Sonuç:** Integrated OFI eşanlı etkiyi daha iyi açıklıyor; gecikmeli OFI öngörüsü var ama **"kısa ufuklarda ortaya çıkıyor ve hızla sönüyor."**

### 8. Kolm, Turiel & Westray (2023) — "Deep Order Flow Imbalance"
- **Künye:** Mathematical Finance 33(4), 1044–1081 (hakemli, Wiley paywalled: https://onlinelibrary.wiley.com/doi/10.1111/mafi.12413 · RePEc: https://ideas.repec.org/a/bla/mathfi/v33y2023i4p1044-1081.html)
- **Veri:** 115 Nasdaq hissesi, yüksek frekanslı LOB; derin öğrenme.
- **Sonuç:** Order flow girdileri ham LOB'u geçiyor; **etkin öngörü ufku ~2 fiyat değişimi** — ML ile bile alfa mikro-ufukta kalıyor.

### 9. Aït-Sahalia, Fan, Xue & Zhou (2022) — "How and When are High-Frequency Stock Returns Predictable?"
- **Künye:** NBER WP 30366: https://www.nber.org/papers/w30366 · Management Science (paywalled): https://pubsonline.informs.org/doi/10.1287/mnsc.2022.02435
- **Sonuç:** Kısa ufukta öngörü "large, systematic and pervasive"; değeri milisaniye ölçeğindeki veri zamanlılığıyla hızla artıyor — **kenar hız kiminse onun**.

### 10. Cartea, Donnelly & Jaimungal (2018) — "Enhancing Trading Strategies with Order Book Signals"
- **Künye:** Applied Mathematical Finance 25(1) (hakemli). Oxford ORA: https://ora.ox.ac.uk/objects/uuid:006addde-3a03-4d75-89c1-04b59026e1c0 · SSRN: https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2668277
- **Veri:** Nasdaq, 11 hisse; kalibrasyon Oca–Haz 2014, test Tem–Ara 2014 (gerçek out-of-sample).
- **Sonuç:** İmbalance sinyali **limit emirli (maker)** stratejinin kârını "considerably boosts" — mekanizma adverse selection'ı düşürmek. Literatürün işaret ettiği **doğru kullanım şekli**: yön stratejisi değil, execution/pasif dolum sinyali.

### 11. Silantyev (2019) — "Order Flow Analysis of Cryptocurrency Markets"
- **Künye:** Digital Finance 1, 191–218 (hakemli, paywalled): https://link.springer.com/article/10.1007/s42521-019-00007-w
- **Veri:** BitMEX XBTUSD perp, 1s ve 1dk agregasyonlar.
- **Sonuç:** **TFI (agresif işlem dengesizliği) aggregate OFI'dan daha iyi açıklıyor** — kripto için pratik detay: kitap imbalance'ı yerine taker imbalance'ı izle; taker buy/sell hacmi Binance'in ücretsiz akışında zaten var.

### 12. Lu, Reinert & Cucuringu (2024) — "Conditional Order Imbalance in Equity Markets"
- **Künye:** arXiv v2: https://arxiv.org/abs/2209.10334 · SSRN: https://papers.ssrn.com/sol3/papers.cfm?abstract_id=4363082
- **Veri:** 457 S&P 500 hissesi, 2017–2020, günlük rebalance.
- **Sonuç:** En iyi "conditional order imbalance" stratejisi **Sharpe 1.79 (brüt)**; çarpıcı kontrast: **klasik koşulsuz imbalance stratejileri negatif Sharpe**. Maliyet uygulanmamış; 457 hisselik günlük ciroyla perakende maliyetinde ayakta kalması beklenmez.

### 13. ClusterLOB — Zhang, Cucuringu, Shestopaloff & Zohren (2025)
- **Künye:** arXiv: https://arxiv.org/abs/2504.20349
- **Sonuç:** Emir olaylarını 3 davranış kümesine ayırıp (yönlü/fırsatçı/market-maker) küme-bazlı OFI; benchmark'ları geçiyor ama sayısal Sharpe/maliyet metinden çıkarılamadı (brüt kabul edin). MBO verisi perakende erişimi dışında.

### 14. Takahashi (2025) — "Returns and Order Flow Imbalances" (E-mini)
- **Künye:** arXiv: https://arxiv.org/abs/2508.06788
- **Sonuç:** S&P 500 E-mini'de fiyat–flow şokları **~1 saniye içinde sönüyor**; haber anlarında price impact artıyor, flow impact düşüyor. Endeks vadelisi için OFI ufkunun ölçüsü: bir saniye.

### 15. Kısa notlar
- **Scaillet, Treccani & Trevisan (2017)** — Mt. Gox BTC'de OFI fiyat sıçramalarını öngörüyor: https://arxiv.org/abs/1704.08175 (strateji/maliyet yok).
- **Xu, Gould & Howison (2019)** — çok seviyeli OFI, eşanlı açıklamayı artırıyor: https://arxiv.org/abs/1907.06230

---

## Perakende uygulanabilirlik (1s–15m bar, ücretsiz/ucuz feed)

1. **Ufuk uyumsuzluğu ana bulgu.** Sinyalin yaşadığı yer tık–saniyeler (1 tık, ~2 fiyat değişimi, ~1s). 1dk+ barda ölçülen imbalance, çoğunlukla zaten fiyata geçmiş akışın kaydı.
2. **Maliyet aritmetiği.** Binance perp taker RT ~2–5+ bps; saniye-ufuk OFI kenarları bps kesirleri. Hisse tarafında hakemli sonuç aynı: öngörü gerçek, maliyet sonrası strateji marjinal/yok.
3. **Nerede hayatta kalıyor:** maker tarafında (adverse selection azaltma, pasif dolum konumlandırma) — ücret ödeyen değil toplayan taraf; orada da latency ve kuyruk pozisyonu belirleyici.
4. **Bu repo için gerçekçi kullanım:** Silantyev bulgusuyla tutarlı olarak **taker buy/sell imbalance'ını (kline taker_buy_volume) bağımsız alfa değil, mevcut teyit politikasındaki hacim/momentum filtresine ek koşullandırma özelliği** olarak kullanmak literatürle uyumlu tek yol. "OFI kesişti → al" tipi bar-bazlı taker stratejisinin maliyet sonrası çalıştığına dair yayınlanmış kanıt yok — arama eksikliğinden değil, mekanizmadan.
5. **Baz oranlar:** Brüt yüksek-Sharpe preprint sonuçları (COI 1.79, maker 5.47) maliyet tablosu olmadan Harvey-Liu-Zhu ölçütüyle zayıf kanıt.

## Doğrulanamayan ipuçları (teyitsiz)

- **Tony Li — "OFI and the Decay of Price Impact in CME Ether Futures"** (SSRN 6772279, sayfa 403 verdi): https://papers.ssrn.com/sol3/papers.cfm?abstract_id=6772279 — repo evrenine yakın, açılabilirse bakmaya değer.
- **Carl Jessen — "Implementation and Evaluation of an OFI Trading Algorithm"** (SSRN 2778743, açılmadı): https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2778743
- **Easley, López de Prado & O'Hara — VPIN** (RFS 2012) ve **Andersen & Bondarenko'nun VPIN eleştirisi** (JFM 2014) — hafızadan; canlı link doğrulanmadı.
- **hftbacktest — "Market Making with Alpha: Order Book Imbalance"** (pratisyen): https://hftbacktest.readthedocs.io/en/latest/tutorials/Market%20Making%20with%20Alpha%20-%20Order%20Book%20Imbalance.html — Binance perp'te maliyet-gerçekçi açık kaynak simülasyon altyapısı.

## Önerilen takip sorguları

1. \`"order flow imbalance" "perpetual" maker fee net Sharpe site:arxiv.org\`
2. \`"queue imbalance" market making backtest latency queue position\`
3. \`"trade flow imbalance" OR "taker buy ratio" bitcoin 1-minute predictability out-of-sample\`
