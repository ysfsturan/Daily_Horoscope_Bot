<h1 align="center">Daily Horoscope Bot</h1>

<p align="center">
  Serverless Python &amp; Telegram astrology assistant computing VSOP87 natal/transit charts and crafting personalized guidance with Google Gemini Flash.<br />
  <em>VSOP87 astronomi motoru ile doğum ve transit haritası hesaplayıp Google Gemini Flash ile Telegram'a günlük burç rehberi gönderen sunucusuz Python botu.</em>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.12" />
  <img src="https://img.shields.io/badge/Google%20Gemini-Auto%20Flash-F38020?style=flat-square&logo=google&logoColor=white" alt="Google Gemini Flash" />
  <img src="https://img.shields.io/badge/VSOP87-astronomy--engine-5E81AC?style=flat-square" alt="astronomy-engine" />
  <img src="https://img.shields.io/badge/Telegram-Bot-26A5E4?style=flat-square&logo=telegram&logoColor=white" alt="Telegram Bot" />
  <img src="https://img.shields.io/badge/GitHub%20Actions-Automated-2088FF?style=flat-square&logo=githubactions&logoColor=white" alt="GitHub Actions" />
  <img src="https://img.shields.io/badge/License-GPL--3.0-3B4252?style=flat-square" alt="License: GPL-3.0" />
</p>

<p align="center">
  <a href="#english"><img src="https://img.shields.io/badge/Language-English-5E81AC?style=flat-square" alt="English" /></a>
  <a href="#türkçe"><img src="https://img.shields.io/badge/Dil-T%C3%BCrk%C3%A7e-3B4252?style=flat-square" alt="Türkçe" /></a>
</p>

---

## English

### ✨ Features
- **Full Astronomical Calculation (10 Planets + ASC &amp; MC):** Computes ecliptic longitudes for Sun through Pluto plus true **Ascendant** and **Midheaven (MC)** using VSOP87 (`astronomy-engine`) with historical `Europe/Istanbul` DST awareness.
- **Retrograde &amp; Transit-to-Natal Aspect Engine:** Detects planetary retrogrades mathematically (`°/day < 0`) and calculates major transit aspects (`Conjunction`, `Sextile`, `Square`, `Trine`, `Opposition`) against your natal chart.
- **Moon Phases, Illumination &amp; Eclipses:** Reports live Moon phase/illumination, upcoming New Moon and Full Moon dates, and alerts when an eclipse falls within ±3 days.
- **Self-Healing Gemini Flash Discovery:** Discovers active `generateContent` Flash models dynamically via `x-goog-api-key` headers with retries and an offline astronomical fallback.
- **All 81 Turkish Provinces + Custom Lat/Lon:** Turkish character folding for city lookup plus optional `BIRTH_LAT` / `BIRTH_LON` overrides.
- **Multi-Mode &amp; Interactive Telegram Commands:** Supports `daily`, `weekly`, `monthly`, `natal`, `moon`, `compatibility`, and `/burc`, `/harita`, `/ay`, `/retro`, `/haftalik`, `/uyum <Sign>` commands.
- **100% Cloud Automated:** Runs automatically every morning around **10:00 TR (`3 7 * * *` / `07:03 UTC`, off-minute to avoid `:00` Actions queue delays)** via GitHub Actions with IPv4-hardened delivery.

### 📋 Prerequisites
- Telegram Bot Token from [@BotFather](https://t.me/BotFather) and Chat ID from [@userinfobot](https://t.me/userinfobot)
- Free API key from [Google AI Studio](https://aistudio.google.com/app/apikey)
- Python `3.12+` *(for local CLI/listener usage; not required for GitHub Actions)*

### 🚀 Quick Start (GitHub Actions — Free)
1. **Fork** this repository.
2. Under **Settings → Secrets and variables → Actions → Repository secrets**, add the **8 required secrets**:

| Secret Name | Example | Description |
| :--- | :--- | :--- |
| `BOT_TOKEN` | `123456:ABC-DEF...` | Telegram Bot Token from `@BotFather` |
| `CHAT_ID` | `123456789` | Telegram Chat ID *(comma-separated for multiple)* |
| `GEMINI_API_KEY` | `AIzaSyD...` | Google AI Studio API Key |
| `USER_NAME` | `Yusuf` | Name shown in readings |
| `BIRTH_DATE` | `2000-09-26` | Birth date (`YYYY-MM-DD` or `DD.MM.YYYY`) |
| `BIRTH_TIME` | `04:00` | Birth time (`HH:MM`) |
| `BIRTH_CITY` | `Kastamonu` | Birth city *(any of 81 Turkish provinces)* |
| `USER_GOAL` | `Career & Software` | Focus area for daily advice |

> **Optional Repository Variables (`Settings → Variables`):** `GEMINI_MODEL`, `LANGUAGE` (`tr`/`en`), `TONE` (`dengeli`/`motive`/`mistik`/`kisa`), `SHOW_CHART_SUMMARY` (`true`/`false`), `SHOW_FOOTER`, `BIRTH_LAT`, `BIRTH_LON`, `TIMEZONE` (`Europe/Istanbul`), `PARTNER_SIGN`.

3. Open the **Actions** tab and enable workflows. You can trigger any mode manually anytime via **Daily Horoscope Bot → Run workflow**.

### ⚙️ Usage & Configuration (Local CLI & Tests)
```bash
git clone https://github.com/ysfsturan/Daily_Horoscope_Bot.git
cd Daily_Horoscope_Bot
python -m venv .venv
pip install -r requirements.txt

# Astronomical chart & Moon phase only (no API key needed)
python main.py --chart-only

# Preview full daily reading without sending to Telegram
python main.py --mode daily --dry-run

# Compatibility or weekly reading preview
python main.py --mode compatibility --partner Boğa --dry-run
python main.py --mode weekly --dry-run

# Interactive Telegram command listener (/burc, /ay, /retro ...)
python main.py --listen

# Run unit tests
python -m unittest discover -s tests -v
```

---

## Türkçe

### ✨ Özellikler
- **Tam Astronomik Hesaplama (10 Gezegen + Yükselen + MC):** Güneş'ten Plüton'a tüm gezegenlerin ekliptik derecelerini, **Yükselen (ASC)** ve **Tepe Noktası (MC)** burçlarını VSOP87 (`astronomy-engine`) ile hesaplar; geçmiş `Europe/Istanbul` yaz/kış saati farkını otomatik doğru alır.
- **Transit–Natal Açıları & Retro Tespiti:** Gökyüzü gezegenlerinin doğum haritanıza yaptığı açıları (`Kavuşum ☌`, `Sekstil ⚹`, `Kare □`, `Üçgen △`, `Karşıt ☍`) orb sırasıyla çıkarır ve **Retro (℞)** gezegenleri saptar.
- **Ay Evresi, Aydınlanma & Tutulma Takvimi:** Ay'ın o günkü evresini, aydınlanma yüzdesini, bir sonraki **Yeni Ay / Dolunay** tarihlerini ve ±3 gün içindeki **Güneş/Ay tutulmalarını** algılar.
- **Otomatik Güncel Gemini Flash Keşfi:** Google AI API üzerinden aktif en güncel `gemini-*-flash` modellerini dinamik bulur, `x-goog-api-key` başlığıyla güvenle bağlanır ve kesintilerde çevrimdışı özet üretir.
- **81 İl Koordinat Desteği & Özel Enlem/Boylam:** Türkiye'nin 81 ilini Türkçe karakter uyumlu olarak tanır; yurt dışı için `BIRTH_LAT` / `BIRTH_LON` girilebilir.
- **Çoklu Kip & Etkileşimli `/` Komutları:** `daily`, `weekly`, `monthly`, `natal`, `moon`, `compatibility` kiplerini ve `/burc`, `/harita`, `/ay`, `/retro`, `/haftalik`, `/uyum <Burç>` komutlarını yalnızca tanımlı `CHAT_ID` hesaplarından kabul eder.
- **%100 Bulut Otomasyonu:** GitHub Actions üzerinden her sabah **Türkiye saatiyle ~10:00'da** (`3 7 * * *` / `07:03 UTC`, `:00` kuyruk yoğunluğundan kaçınmak için) otomatik çalışır.

### 📋 Gereksinimler
- [@BotFather](https://t.me/BotFather) üzerinden Telegram Bot Token ve [@userinfobot](https://t.me/userinfobot) üzerinden Chat ID
- [Google AI Studio](https://aistudio.google.com/app/apikey) üzerinden ücretsiz Gemini API anahtarı
- Python `3.12+` *(yalnızca yerel CLI/dinleyici için; GitHub Actions için gerekmez)*

### 🚀 Kurulum ve Hızlı Başlangıç (GitHub Actions — Ücretsiz)
1. Sağ üstten projeyi **Fork** edin.
2. Telegram'da botunuzu oluşturup mutlaka **`/start`** yazın.
3. Deponuzda **Settings → Secrets and variables → Actions → Repository secrets** bölümüne **8 sırrı** ekleyin:

| Değişken İsmi (Secret) | Örnek Değer | Açıklama |
| :--- | :--- | :--- |
| `BOT_TOKEN` | `123456:ABC-DEF...` | BotFather'dan alınan Telegram Token |
| `CHAT_ID` | `123456789` | Telegram Chat ID *(birden fazla kişi için virgülle ayırın)* |
| `GEMINI_API_KEY` | `AIzaSyD...` | Google AI Studio API Anahtarı |
| `USER_NAME` | `Yusuf` | Hitap edilecek ad |
| `BIRTH_DATE` | `2000-09-26` | Doğum tarihi (`YYYY-AA-GG` veya `GG.AA.YYYY`) |
| `BIRTH_TIME` | `04:00` | Doğum saati (`SS:DD`) |
| `BIRTH_CITY` | `Kastamonu` | Doğum şehri *(81 ilden biri)* |
| `USER_GOAL` | `Yazılım ve Kariyer` | Yorumların odaklanacağı ana hedef |

> **İsteğe Bağlı Ek Ayarlar (`Variables`):** `GEMINI_MODEL`, `LANGUAGE` (`tr`/`en`), `TONE` (`dengeli`/`motive`/`mistik`/`kisa`), `SHOW_CHART_SUMMARY` (`true`/`false`), `SHOW_FOOTER`, `BIRTH_LAT`, `BIRTH_LON`, `TIMEZONE`, `PARTNER_SIGN`.

4. **Actions** sekmesine girip iş akışlarını aktif edin. İstediğiniz an **Daily Horoscope Bot → Run workflow** menüsünden manuel tetikleyebilirsiniz.

### ⚙️ Kullanım ve Yapılandırma (Yerel CLI & Testler)
```bash
git clone https://github.com/ysfsturan/Daily_Horoscope_Bot.git
cd Daily_Horoscope_Bot
python -m venv .venv
pip install -r requirements.txt

# Sadece astronomik harita ve Ay evresi (API anahtarı gerekmez)
python main.py --chart-only

# Telegram'a atmadan tam günlük yorum önizlemesi
python main.py --mode daily --dry-run

# Partner burç uyumu veya haftalık yorum
python main.py --mode compatibility --partner Boğa --dry-run
python main.py --mode weekly --dry-run

# Anlık Telegram komut dinleyici (/burc, /ay, /retro ...)
python main.py --listen

# Birim testlerini çalıştırma
python -m unittest discover -s tests -v
```

---

## 📁 Proje Yapısı / Project Structure

```text
Daily_Horoscope_Bot/
├── .github/
│   ├── dependabot.yml
│   └── workflows/
│       └── horoscope.yml       # Scheduled ~10:00 TR & manual dispatch workflow
├── src/
│   ├── astrology.py            # VSOP87 planetary, ASC/MC, transit & moon calculations
│   ├── bot_commands.py         # Interactive Telegram / command handlers
│   ├── config.py               # Environment & secrets loader
│   ├── gemini_client.py        # Dynamic Gemini Flash discovery & fallback
│   ├── main.py                 # Application entrypoint & modes
│   ├── models.py               # Data models
│   └── telegram_client.py      # IPv4-hardened Telegram delivery
├── tests/
│   └── test_horoscope_bot.py   # Unit tests
├── .env.example
├── .gitignore
├── LICENSE                     # GNU General Public License v3.0
├── main.py
├── requirements.txt
└── README.md
```

## ⚠️ Yasal Uyarı / Disclaimer

Bu bot, VSOP87 astronomik gökyüzü hesaplamaları ve yapay zekâ modelleri kullanarak içerik üretmektedir. Üretilen içerikler yatırım, sağlık veya hukuk tavsiyesi niteliği taşımaz; bilgi, eğlence ve kişisel motivasyon amaçlıdır.  
*(Content is generated for informational and entertainment purposes only and does not constitute medical, legal, or financial advice.)*

## 📄 Lisans / License

Bu proje [GNU GPLv3](LICENSE) lisansı ile sunulmaktadır.  
*(This project is licensed under [GNU GPLv3](LICENSE).)*

---

<p align="center">
  Made w/❤️ by <strong>Yusuf Sami Turan</strong> ·
  <a href="https://ysfsturan.github.io/">Portfolio</a> ·
  <a href="https://www.linkedin.com/in/yusufsamituran/">LinkedIn</a>
</p>
