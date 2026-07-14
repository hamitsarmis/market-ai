# ICT / Smart Money Concepts — Akademik Literatür Taraması

> paper-scout koşusu, 2026-07-12. Sorgu: "ict strategy" (liquidity sweep / stop
> hunt, MSS/BOS, FVG, order block, kill zone — dogrudan testler + akademik
> karsiliklar + maliyet-sonrasi kanit). Künyeler canli URL'de dogrulandi.

## Sonuç özeti

ICT/SMC kavramları kendi adlarıyla hakemli literatürde **hiç test edilmemiş**
(arXiv q-fin: "smart money concepts", "fair value gap", "liquidity sweep",
"stop hunting" → 0 sonuç). Doğrudan testler yalnızca iki düşük kaliteli/yağmacı
görünümlü dergide (Sharpe 2+ iddialı, tekrarlanmamış). Kavramların akademik
karşılıkları ise gerçek: stop-loss kümelenmesi ve fiyat kaskadları (Osler, JoF
2003 + JIMF 2005) — ama fiyat dinamiği olarak, tradable strateji olarak değil.
Seans etkileri ("kill zone" akrabası) en güçlü maliyet-sonrası kanıta sahip
(Gao 2018 JFE: ETF'de ~1.2bp sonrası %6.5/yıl) ama BTC'de spot ücretlerde
ölüyor (Shen 2022) ve overnight drift 2021'den beri kaybolmuş (NY Fed 2026).
Gap literatürü FVG anlatısının tersini buluyor: gaplerin ~%80'i 5 günde
dolmuyor, kârlı yön devam yönü (Caporale & Plastun 2017). Order block ve
MSS/BOS için doğrudan ciddi test yok.

## A. Akademik karşılıklar — hakemli

1. **Osler (2005), JIMF 24(2), 219–241** — stop avının hakemli temeli.
   Reuters dakikalık kotasyon + RBS'nin 9.655 gerçek emri. Stop-loss'lar
   yuvarlak sayının hemen altında/üstünde kümeleniyor; fiyat kümeye ulaşınca
   trend hızlanıyor (kaskad), tepki TP'ye tepkiden büyük ve uzun. Strateji/
   maliyet testi YOK. Yön: sweep sonrası DEVAM, ICT'nin dönüş girişi bu
   makaleden çıkmıyor. https://ideas.repec.org/a/eee/jimfin/v24y2005i2p219-241.html ·
   ücretsiz: https://faculty.georgetown.edu/evansm1/New%20Micro/osler1.pdf
2. **Osler (2003), JoF 58(5), 1791–1819** (SR 125, 2001) — TP kümelenmesi →
   seviyede dönüş; SL kümelenmesi → kırılımda ivmelenme (BOS'un en yakın
   akademik akrabası). https://ideas.repec.org/p/fip/fednsr/125.html
3. **Gao, Han, Li & Zhou (2018), JFE 129(2)** — market intraday momentum;
   ~1.2bp yarı-spread sonrası %6.52/yıl (komisyon ihmal), R² %1.6–2.6.
   Kill-zone'un en sağlam maliyet-sonrası akrabası.
   https://ideas.repec.org/a/eee/jfinec/v129y2018i2p394-414.html
4. **Shen, Urquhart & Wang (2022), Financial Review 57(2)** — aynı etki
   Bitcoin'de: OOS Sharpe 1.15 BRÜT; işlem başına 3–10bp kâr, 25bp spot ücrette
   makalenin ifadesiyle "kârlı değil".
   https://centaur.reading.ac.uk/100181/3/21Sep2021Bitcoin%20Intraday%20Time-Series%20Momentum.R2.pdf
5. **Boyarchenko, Larsen & Whelan (2023), RFS 36(9)** — Overnight Drift:
   S&P getirisinin büyük kısmı 02:00–03:00 ET (~%3.6/yıl, 1998–2019). Yazarların
   2026 NY Fed yazısı: 2021'den beri SIFIRA yakın — yayın-sonrası çürümenin
   ders kitabı örneği. https://libertystreeteconomics.newyorkfed.org/2026/07/the-disappearing-overnight-drift/
6. **Caporale & Plastun (2017), Investment Analysts Journal 46(4)** — gap
   anomalisi: gaplerin ~%80'i 5 günde DOLMUYOR; gap günü hareket gap yönünde;
   maliyet-dahil robot z=2.43/3.15. FVG "dolar" varsayımının hakemli tersi.
   https://bura.brunel.ac.uk/bitstream/2438/14372/5/FullText.pdf
7. **Elaut, Frömmel & Lampaert (2018), JFM 37** — intraday momentum likidite
   sağlayıcıların gecelik risk kaçınmasından; seans saatleri güçlendiriyor.
   https://ideas.repec.org/a/eee/finmar/v37y2018icp35-51.html
8. **Lou, Polk & Skouras (2019), JFE 134(1)** — 14 stratejinin kârı ya tamamen
   gece ya tamamen gündüz; dilim ayrımı zorunlu.
   https://personal.lse.ac.uk/polk/research/TugOfWar.pdf

## B. Doğrudan ICT/SMC testleri — güvenilmez

9. **Kondapally (2026), World J. Applied Math & Stats** — tek doğrudan FVG
   testi: 32.202 FVG, maliyet sonrası %28.3/yıl, Sharpe 1.87 İDDİASI. Yağmacı
   dergi işaretleri: 11 günde kabul, anahtar kelimeler başka makaleye ait.
   Kanıt sayılmaz. https://mkscienceset.com/articles_file/862-_article1772532938.pdf
10. **Whorra, Chandra & Lamba (2024), IJNRD 9(11)** — SMC+LSTM, Sharpe 2.37
    iddiası, maliyet varsayımı verilmemiş, kod pseudocode. Kanıt değeri ~sıfır.
    https://www.ijnrd.org/papers/IJNRD2411009.pdf

## Maliyet-sonrası kanıt özeti

| Kavram | Hakemli maliyet-sonrası kanıt |
|---|---|
| Liquidity sweep / stop hunt | Yok (Osler fenomeni belgeliyor, strateji testi yok) |
| MSS / BOS | Yok |
| FVG / imbalance | Aleyhte (gapler dolmuyor; kârlı yön devam) |
| Order block | Yok |
| Kill zone / seans | Gao 2018 ETF'de sağ kalıyor; BTC spotta ölüyor; overnight drift 2021+ kayıp |

## Doğrulanamayan ipuçları

- Baltussen, Da, Lammers & Martens (2021), JFE 142(1) — (önceki taramada doğrulanmıştı)
- Plastun, Caporale ve diğ. (2020), NAJEF — gap anomalisinin zayıflaması
- Breedon & Ranaldo (2013), JMCB — seans saati FX getirileri
- Kaminski & Lo (2014), JFM — stop-loss kuralları

## Önerilen takip sorguları

1. `site:arxiv.org bitcoin liquidation cascades order flow perpetual`
2. `"psychological barriers" OR "round number effects" bitcoin cryptocurrency returns`
3. `"intraday seasonality" cryptocurrency hour-of-day returns transaction costs`
