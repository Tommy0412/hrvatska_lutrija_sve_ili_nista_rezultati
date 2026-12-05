Scraper za https://www.lutrija.hr/hl/rezultati/sve-ili-nista  ->  CSV

Stranica je React SPA: u HTML-u je samo prvih 10 kola, ostala se ucitavaju
klikom na "PRIKAZI VISE" (API poziv). Skripta radi na 3 nacina:

  live (default)   Playwright otvori stranicu, klika "PRIKAZI VISE" dok ima gumba,
                   hvata JSON odgovore API-ja (kolo, datum, brojevi, redoslijed
                   izvlacenja, uplata, dobitnici) + DOM kao fallback
  --latest         samo zadnjih 10 kola iz pocetnog HTML-a (za dnevni run uz --seed)
  --html FILE      parsira spremljenu stranicu (Ctrl+S) i/ili raw page source

Instalacija:
  pip install beautifulsoup4 lxml playwright && playwright install chromium

Primjeri:
  python3 lutrija_scraper.py -o sve_ili_nista.csv
  python3 lutrija_scraper.py --headed                 # vidi browser (debug)
  python3 lutrija_scraper.py --od 17.05.2022 --do 05.12.2026
  python3 lutrija_scraper.py --html index1.html
