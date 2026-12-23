<img src="bf2map/ikona/koparka.svg" width="96" alt="">

# Edytor map BF2 / Project Reality

**Polski** · [English](README.en.md)

## Pobranie i uruchomienie

1. Zainstaluj [Python](https://www.python.org/downloads/) 3.11 lub nowszy i zaznacz w instalatorze **Add python.exe to PATH**.
2. Na stronie repozytorium kliknij **Code > Download ZIP** i rozpakuj plik.
3. Dwuklik na `uruchom.bat`. Za pierwszym razem sam doinstaluje biblioteki, potem startuje od razu.

Skrót z ikoną koparki zrobisz w menu **Pomoc > Utwórz skrót na pulpicie**. Na `uruchom.bat` można też przeciągnąć folder mapy.

Język programu jest taki jak w Windows (polski, a poza nim angielski). Zmienisz go w **Pomoc > Język / Language**.

### Aktualizacje

Program sprawdza przy starcie, czy na GitHubie jest nowsza wersja, i pokazuje wtedy niebieski przycisk w prawym górnym rogu.
Po kliknięciu pobiera ją, sprawdza, czy się uruchamia, podmienia pliki programu i włącza się ponownie. Mapy, ustawienia, grupy
i kopie zapasowe zostają, a poprzednia wersja leży w `.aktualizacja/stara`. Sprawdzanie wyłączysz w menu **Pomoc**.
Pobiera tylko pliki z tego repozytorium i niczego o Tobie ani o mapach nie wysyła. Własne zmiany w kodzie programu zostaną zastąpione.

Wydanie nowej wersji: dopisz wpis z wyższym numerem na początku `historia` w `wersja.json` i wypchnij na `main`.
Samo wypchnięcie kodu nikomu nic nie proponuje. Release na GitHubie nie jest potrzebny.

## Typowa praca

1. **Plik > Nowa mapa z prawdziwego miejsca**: wklej współrzędne albo link z Map Google, kliknij Podgląd, potem Utwórz mapę.
   Podgląd pokazuje obszar gry (primary) i otoczenie (secondary) z podziałką w metrach i prawdziwymi wysokościami n.p.m.
   Dla gotowego pliku (`.raw`, 16-bitowy `.png`, `.tif`) wybierz **Nowa mapa z heightmapy**.
   Żeby zacząć od zera, wybierz **Nowa pusta mapa**: podajesz rozmiar, wysokość równiny, podłoże i ewentualnie poziom wody.
2. **Teren > Zakres wysokości i poziom wody**: najniższy i najwyższy punkt mapy w metrach.
3. Dział **Teren**: podnieś/obniż, wygładź, wyrównaj, nierówności, równy zjazd. Dział **Podłoże**: detal i kolor ziemi.
   Okopy i leje: **Ostre cięcie**, **Okop**, **Kratery** (opis niżej).
4. Drogi: **Drogi > Wczytaj drogi z OpenStreetMap**, a ręcznie **Rysuj drogę** i **Popraw drogę** (opis niżej).
5. Pola: **Obrysuj pole** (narożniki, potem Enter) albo **Maluj pole kępami**.
   Zapis scala każde pole w jeden obiekt, którego środek leży na wierzchołku siatki terenu.
6. Rośliny: **Drzewa (overgrowth)** i **Trawa (undergrowth)** (opis niżej).
7. Obiekty: budynki, płoty, kamienie, dym i ogień (opis niżej).
8. Rozgrywka: flagi, pojazdy, punkty odrodzenia i granice (opis niżej).
9. Dźwięki, a na koniec niebo, mgła i minimapa (opis niżej).
10. **Sprawdź mapę** na górnym pasku (Ctrl+K): wiszące i zakopane obiekty, budynki na drogach, błędy flag, brakujące dźwięki.
11. **Ctrl+S**, a potem otwórz mapę w BF2Editorze i zapisz ją tam. BF2Editor kompiluje teren (`terraindata.raw`),
    kolizje drzew i lightmapy.

Sterowanie jest opisane w programie pod F12.

## Układ okna
- **Po lewej** działy w kolejności pracy: teren, podłoże, drogi, pola, rośliny, obiekty, ruchome, rozgrywka, dźwięki, na koniec. Klawisze 1–9 i 0 przełączają działy.
- **Po prawej** narzędzia wybranego działu i ustawienia wybranego narzędzia. Rzadziej używane są zwinięte pod nagłówkami ze strzałką, a program pamięta, które rozwiniesz. Napis „włączone” oznacza, że zwinięty warunek działa.
- **„Na całej mapie”** na dole panelu to polecenia dla całej mapy, np. drogi z OpenStreetMap. Te same są w menu Mapa.
- **Na górze** zapis (pomarańczowy, gdy są niezapisane zmiany), cofanie, przełączniki podglądu, kontrola mapy i minimapa.
- **Ctrl+F** szuka narzędzia po nazwie albo słowie, np. „winda”, „las”, „spawn”. Działa bez polskich znaków.
- **Na koniec** prowadzi krok po kroku przez dokończenie mapy, razem z tym, co trzeba zrobić w BF2Editorze.

## Detal

Mapa ma 6 warstw detalu, a kolor i detal to osobne rzeczy. Kolor widać z daleka, a detal z bliska.
**Maluj detalem** działa w trzech trybach: detal i kolor, tylko detal, tylko kolor.

- Kolor bierze się **z tekstury** albo **z palety**. Paleta jest wspólna z narzędziem **Maluj kolorem**.
  **Dodaj do palety** zapisuje bieżący kolor, a prawy przycisk myszy na kolorze go usuwa. Program pamięta paletę po zamknięciu.
- Ctrl + klik wybiera detal spod kursora, a gdy kolor jest z palety, także kolor.
- Warunek nachylenia lub wysokości ogranicza pędzel, np. skała tylko na zboczach powyżej 25°.
  Przycisk pod warunkami nakłada warstwę na całą mapę naraz.
- Teksturę detalu, jej wielkość i powierzchnię w grze można zmienić dla każdej warstwy. Tej zmiany nie cofa Ctrl+Z.
- F1 pokazuje kolor z detalem, F2 sam kolor, F3 rozkład warstw.

## Drogi

- **Rysuj drogę**: klikaj punkty, Enter kończy. Końce przyciągają się do innych dróg.
- **Popraw drogę**: kliknij drogę i przeciągaj punkty. Ctrl + klik dodaje lub usuwa punkt. Delete usuwa drogę.
- Nowa droga od razu wyrównuje teren i maluje pod sobą podłoże. Obie rzeczy można wyłączyć.
  Po przesunięciu drogi kliknij **Dopasuj teren do tej drogi**. Ślad w starym miejscu zostaje, więc przy dużej
  zmianie lepiej cofnąć (Ctrl+Z) i narysować drogę od nowa.
- Lista rodzajów dróg pokazuje ich tekstury, a obok wskazanej pozycji duży podgląd.
- Szerokość wynika z rodzaju drogi, tak jak w BF2Editorze. Droga kończy się na krawędzi mapy.
- Po zmianie terenu zapis sam dopasowuje siatki dróg, pod którymi teren się ruszył.

### Skrzyżowania

- Skrzyżowanie to osobna siatka, taka jak skompilowana droga: gładka nawierzchnia bez pasów, zaokrąglone naroża
  i krawężniki biegnące po łuku. Drogi pod nią są wycięte, więc nic nie migocze ani się nie nakłada.
- Powstają same przy rysowaniu drogi i przy imporcie z OpenStreetMap. Na gotowej mapie użyj
  **Drogi > Zrób brakujące skrzyżowania**.
- Narzędzie **Skrzyżowanie**: klik tworzy albo wybiera. Promień łuków i nawierzchnię można zmienić, Delete usuwa.
- Droga polna dochodząca do asfaltu nie dostaje skrzyżowania. Po prostu zanika na jego brzegu.
- Czerwony punkt oznacza miejsce, gdzie drogi już się nie schodzą albo jest za ciasno.
- BF2Editor nie pokazuje tych skrzyżowań (widać je w tym edytorze i w grze), a przy zapisie może usunąć z `Init.con`
  wpis `run Skrzyzowania.con`. Otwórz potem mapę tutaj: program to wykryje i przy zapisie doda wpis z powrotem.
- Po zapisie w wersji 1.3 siatki ze starszych wersji liczą się od nowa: na zakrętach nie zostają już kliny obok łuków.

### Drogi z OpenStreetMap

- Nowa mapa z prawdziwego miejsca sama proponuje wczytanie dróg. Na innej mapie podaj współrzędne środka:
  północ mapy musi być prawdziwą północą, a skala 1:1.
- Każdemu rodzajowi (główne, lokalne, ulice, brukowane, szutrowe, polne, podjazdy, ścieżki) przypisujesz drogę z PR.
- Mosty dłuższe niż 12 m i tunele są pomijane. Miejsca mostów pokazują czerwone kółka: tam postaw obiekt mostu.
- Wczytane drogi nazywają się `osm_...` i poprawia się je jak każde inne. Ponowny import je zastępuje,
  a dróg narysowanych ręcznie nie rusza. Ctrl+Z cofa cały import.
- Największa mapa PR ma 383 drogi, więc w mieście wyłącz mniej ważne rodzaje.

## Okopy i kratery

- **Ostre cięcie** wycina rów o stałej głębokości. Kolejne przejścia go nie pogłębiają. Ctrl usypuje wał.
- **Okop**: klikaj linię, Enter kopie. Wzór: zygzak, blankowy albo prosty, z wałem i łagodnymi wyjściami na końcach.
- **Kratery**: klik albo przeciągnięcie rozrzuca leje o losowej wielkości, które na siebie nie wpadają.
- Okop i kratery malują ziemię i usuwają stamtąd rośliny. Obie rzeczy można wyłączyć.
- Ostrość ogranicza siatka terenu: skarpa zajmuje co najmniej jedno oczko, na większości map 2 m, na 4-kilometrowych 4 m.

## Drzewa i trawa

- Zestaw to grupa roślin o wspólnym numerze, tak jak materiał w BF2Editorze. Gotowe zestawy można dodać z innych map PR,
  a **Edytuj rośliny** zmienia modele, gęstość i odstępy. Mapa mieści 15 zestawów.
- Każdy zestaw ma obrazki swoich roślin z wysokością. Są też w oknie zestawów z innych map, w tabeli roślin i na liście modeli.
- Pędzel omija drogi, skrzyżowania i pola. Można go ograniczyć do nachylenia, wysokości albo jednej warstwy detalu,
  a przycisk pod warunkami robi to na całej mapie naraz. Mała twardość daje rozproszony brzeg lasu.
- Kolor na terenie pokazuje, gdzie jest który zestaw. Drzewa w podglądzie (F6) stoją w przybliżonych miejscach,
  a ich liczba wychodzi od 0,7 do 1,3 tego, co kompiluje BF2Editor.
- Po zmianie drzew skompiluj overgrowth w BF2Editorze, bo tam powstają kolizje. Po zmianie zestawów trawy zapisz mapę
  w BF2Editorze, żeby powstał `Undergrowth.dat`.

Liście, krzewy, żywopłoty i siatki maskujące są w podglądzie przezroczyste tak jak w grze (`RaShaderLeaf.fx`). Program poznaje je
tak: model leży w `objects/vegitation`, a materiał ma technikę `Base`. Ta sama tekstura w innym folderze będzie nieprzezroczysta.

### Trawa 3D (F9)

W promieniu `ViewDistance` z `Undergrowth.cfg` widać prawdziwe kępy: siatki z BF2Editora i tekstury z atlasu mapy, a kolor brany jest
z terenu jak w `Undergrowth.fx`. Miejsca kęp są przybliżone, bo gra losuje je sama. `Density` traktuję jako liczbę kęp na metr
kwadratowy; pliki BF2 tego nie opisują, więc gęstość w grze może być inna. Kępy się nie kołyszą. Kod: `bf2map/grass.py`.

## Chodzenie jako żołnierz (C)

Żołnierz staje tam, gdzie patrzy środek widoku. WASD i mysz, Shift sprint, Spacja skok albo wstanie, Ctrl kucnięcie, Z leżenie, Esc koniec.

- Wysokość oczu z plików PR: 1,47 m stojąc, 0,95 m w kucki, 0,37 m leżąc. Prędkości: bieg 3,9, sprint 7, kucając 2, czołgając się 0,8 m/s.
- Kolizje z siatek żołnierza (`.collisionmesh`, warstwa 2), także pni drzew. Prześwity i wysokość skoku według poradnika PR o wymiarach.
- Przybliżone: przyspieszanie i największe nachylenie na obiektach (60° dla każdego materiału). Zmęczenia nie ma.
- Drzewa z overgrowth stoją w przybliżonych miejscach, a ruchome bramy i windy się nie uruchamiają.

Kod: `bf2map/walk.py`.

## Obiekty

- **Zaznacz / przesuń**: klik albo ramka, przeciąganie przesuwa razem z wysokością terenu.
- **Gizmo**: strzałki przesuwają (Ctrl+1), okręgi obracają (Ctrl+2), żółty kwadrat przesuwa w poziomie. Z Ctrl strzałka robi kopię.
  „Osie obiektu” ustawia strzałki wzdłuż jego ścian.
- **Dwuklik** na obiekcie otwiera okno z dokładnymi wartościami. Przy kilku zaznaczonych przesuwa i obraca je razem.
- **Przyciąganie**: do siatki (Ctrl+3, krok i kąt do wyboru, także siatka terenu i jej połowa) i do rogów, boków i wierzchów sąsiednich
  obiektów (Ctrl+4). Działa też przy stawianiu nowych.
- **Obracanie przy stawianiu**: przeciągaj środkowym przyciskiem myszy, a kliknij nim, żeby zmienić oś (yaw, pitch, roll). Shift +
  środkowy przesuwa wtedy widok, Esc zeruje obrót. Z **Ctrl** obrót skacze co 45° od obecnego kąta, także w gizmie i na kółku z Shift.
- **Kopiowanie**: Ctrl+C, Ctrl+X i Ctrl+V, także między mapami i dwoma oknami edytora. Obiekty lądują pod kursorem. W schowku jest
  zwykły tekst `.con`, więc można też wkleić fragment `StaticObjects.con`.
- **Transformacja**: Ctrl+Shift+C kopiuje położenie i obrót obiektu, a Ctrl+Shift+V nadaje je zaznaczonym. W „Więcej dla
  zaznaczonych” wkleisz samo położenie albo sam obrót.
- **Postaw**: modele z całego PR z obrazkiem i wyszukiwarką, która rozumie też polskie słowa (dom, płot, kamień).
- **Wzdłuż linii**: płoty, mury, słupy. **Pędzel**: losowo rozrzucone kamienie i gruz. **Grupa**: zapisany zestaw obiektów.
- **Obiekty > Postaw budynki z OpenStreetMap**: domy podobnej wielkości w prawdziwych miejscach. Odznacz modele, których nie chcesz.
- **Okop z obiektów**: gotowe moduły okopów układane wzdłuż narysowanej linii (opis niżej).
- **Linia słupów** i **Rurociąg**: słupy z kablami i rury układane wzdłuż narysowanej linii (opis niżej).
- Obiekty stają na ziemi punktem zaczepienia modelu (`anchor` + `anchorOffset`), tak jak w BF2Editorze. „Nad ziemią” liczy się od niego.
- F7 włącza i wyłącza obiekty w podglądzie. Dym i ogień są w kategorii „Efekty (dym, ogień…)”.

### Dym i ogień

Efekty `ambStat_…` widać w podglądzie 3D w ruchu: dym, ogień, mgłę, kurz, śnieg i wodę. Program czyta emitery cząstek z plików moda
i liczy je jak `Particles.fx`. Wyłącza je Widok > Dym i ogień (Shift+F7). Kolory i rozmiary są przybliżone, a płaty wody w wodospadach
(cząstki z siatek), światła i dźwięki efektów nie są pokazane. Kod: `bf2map/effects.py`.

### Linia słupów

- Klikaj zakręty linii, Enter stawia słupy i kable. Zielone punkty to izolatory, do których trafią końce kabli.
- Modelu kabla nie da się rozciągnąć, więc słupy stają w odległościach, na które jest kabel. Zakręt może się przez to przesunąć o kilka metrów.
- Klik w pobliżu istniejącego słupa podłącza linię do niego. Gdy żaden kabel nie pasuje, słup bez innych kabli może się dosunąć.
- Na prostej trzy kable zastępuje jeden potrójny model. `powerline` dostaje pęki `cable100m_powerline`, więc ma stały odstęp 100 m.
- Mocowania słupów z PR są sprawdzone na mapach. W innych słupach program szuka izolatorów w siatce modelu. Kod: `bf2map/wires.py`.

### Rurociąg

- Trzy rodzaje: cienka rura `wpipe_…`, gruby `pipeline_…` i wentylacyjna `vent_pipe_…`. Klikaj zakręty, Enter stawia.
- Skręty są tylko takie, na jakie są kolana: 90°, a w grubym rurociągu także 45°. Długość odcinków też wynika z klocków.
- Rura idzie po terenie, załamując się lekko na złączach. Podpory stają tam, gdzie sięgają ziemi.
- Zacznij przy zielonym punkcie, czyli wolnym końcu istniejącej rury, żeby ją przedłużyć. Kod: `bf2map/pipes.py`.

### Okop z obiektów

Potrzebuje zestawu `izmash_pack` w modzie: foldery `trenches` i `textures` w `objects/staticobjects/izmash_pack`.

- Klikaj kolejne punkty, Enter stawia. Żółty obrys pokazuje moduły, zanim cokolwiek się zmieni. Ctrl+Z cofa obiekty razem z terenem.
- Ziemia pod dnem się obniża, a po bokach podchodzi na nasyp, więc pod okopem nie ma szpar. **Szerokość skarpy** mówi, na ilu metrach
  teren wraca do dawnej wysokości.
- Linia zaczęta albo skończona na istniejącym okopie robi odnogę (T), a druga w tym samym miejscu skrzyżowanie (X). Linia od otwartego
  końca ciągnie okop dalej. Gdy oba końce dochodzą do okopu, łączy się tylko początek.
- **Nieprzyjaciel** to strona, w którą patrzą wnęki strzeleckie i worki.
- Najlepiej działa na siatce terenu 1–2 m. Na 4 m (mapy 4 km) wykop bywa szerszy od nasypu.
- Po zmianie modeli odśwież dane: `python -m bf2map.trench_data <folder trenches> <folder okopy_src>`. Kod: `bf2map/trenches.py`.

## Rozgrywka

- Najpierw wybierz tryb i rozmiar, np. AAS Std (64). Nowy tryb można skopiować z innego.
- **Krok** to kolejność flagi od strony drużyny 1, **Trasa** to jedna z losowanych tras, **Losuj** to liczba flag wybieranych
  w danym kroku. Razem tworzą `supplyGroupId` z poradnika AASv4. Kolorowe linie pokazują trasy.
- Pojazd i punkt odrodzenia należą do najbliższej flagi. Można to zmienić w ramce „Wybrane”.
- **Kontrola AASv4** pokazuje luki w kolejności, brak baz, nierówne trasy i podobne błędy.
- **Frakcje i tickety** zmienia `Init.con`: frakcje, tickety, tempo ich utraty i zasięg widzenia.
- Pliki trybów poprawiane ręcznie, np. CO-OP, edytor zmienia tylko tam, gdzie coś zmienisz. Nietypowych nie rusza i o tym informuje.
- Nazwy flag widoczne w grze trzeba dopisać w plikach lokalizacji PR.

## Niebo, mgła i woda

**Na koniec > Niebo, słońce, mgła i woda**. Ustawienia można wziąć w całości z innej mapy PR. F8 włącza niebo, światło i mgłę
jak w grze także poza tym oknem. Po zmianie słońca policz lightmapy od nowa w BF2Editorze.

- **Słońce tam, gdzie patrzę** stawia słońce w miejscu krzyżyka na środku widoku 3D. Widok obraca prawy przycisk myszy.
  **Pokaż słońce** obraca widok w jego stronę.
- Żółte kółko to słońce, od którego liczy się światło. Powinno leżeć na słońcu namalowanym na niebie. Gdy zmienisz **Obrót nieba**
  albo teksturę, ustaw słońce od nowa.
- Niebo jest nakładane tak jak w `SkyDome.fx` i na siatce kopuły z gry. Chmury w podglądzie stoją w miejscu.

## Minimapa

**Minimapa** na górnym pasku (Ctrl+M) robi obrazek w jednym z dwóch stylów:

- **Mapa topograficzna**: zielone lasy, poziomnice z opisami, szczyty, szare budynki, drogi według rodzaju, tory, mosty, pola, woda.
- **Widok z góry**: zdjęcie mapy z tekstur, drzew i obiektów.

Siatkę A–M / 1–13 i podziałkę PR ma narysowane na samym obrazku, więc edytor też je dorysowuje.
Minimapa nie odświeża się sama. Po większych zmianach zapisz ją jeszcze raz.

## Ruchome obiekty (windy, bramy, szlabany)
Dział **Ruchome**. Wzorem są winda i bramy z Vadso City. Tamtejsze mechanizmy też da się tu otworzyć i obejrzeć.

1. Postaw samo skrzydło bramy, szlaban albo platformę w dziale Obiekty, tam gdzie ma stać zamknięte.
2. **Zrób ruchomy** i kliknij ten obiekt. Program dobiera ruch do kształtu, a w panelu zmienisz kierunek, odległość, zawias, kąt i czas.
3. **Dodaj przycisk** i kliknij ścianę, słupek albo ziemię. W grze działa na klawisz użycia (E).
4. **Spacja** pokazuje ruch. Niebieski cień to położenie końcowe.

- **Powrót**: po ponownym wciśnięciu albo samo po podanym czasie.
- **Kilka naraz**: jeden przycisk może uruchamiać wiele rzeczy, a jedną rzecz może uruchamiać wiele przycisków. „Rusza po” opóźnia start, np. drzwi ruszają, gdy winda już stoi.
- **Winda**: przycisk stoi w miejscu i nie jeździ z kabiną, więc postaw po jednym na każdym piętrze. „Platforma” oznacza, że można na niej stać.
- **Zawias**: silnik obraca model wokół jego punktu zaczepienia. Gdy zawias jest gdzie indziej, program zapisuje w mapie kopię modelu (`objects/staticobjects/mechanizmy`).
- **Dźwięki** z Vadso City są przy zapisie kopiowane do mapy.
- Nie nadają się obiekty złożone z kilku części i takie bez siatki kolizji. Program mówi wtedy dlaczego.
- Obiekt zniszczalny przestaje być zniszczalny, gdy staje się ruchomy.
- Kontrola mapy (Ctrl+K) znajduje rzeczy bez przycisku i przyciski bez rzeczy.

## Dźwięki

Klik dodaje dźwięk, przeciągnięcie ustawia zasięg. **Rozstaw automatycznie** układa odgłosy lasu, wody i otwartego terenu.
Wyzwalacze i ptaki z `AmbientObjects.con` zostają bez zmian, ale ich się tu nie edytuje.

## Co zapisuje edytor

- obiekty: `StaticObjects.con`
- ruchome obiekty: `TriggerableTemplates.con`, `Triggerables.con`, `objects/staticobjects/mechanizmy/`, `Editor/mechanizmy_map_edytor.json`, dźwięki w `common/sound`
- rozgrywka: `Editor/GamePlayObjects.con`, `Editor/Layer.con`, `GameModes/*/*/GamePlayObjects.con`, `Info/<mapa>.desc`, `Init.con`
- niebo i woda: `Sky.con`, `Water.con`; dźwięki: `AmbientObjects.con`
- minimapa: `Hud/Minimap/*.dds`, `Editor/minimap.dds`
- `HeightmapPrimary.raw/.mat`, `HeightmapSecondary_*.raw`, skale w `Heightdata.con` i `Terrain.con`
- tylko zmienione kafle w `Editor/Colormaps` i `Editor/Detailmaps`
- drogi: `Editor/Splines.con` i `Editor/Roads.con` (dla BF2Editora), `Roads/*_compiled.mesh` i `CompiledRoads.con` (dla gry)
- skrzyżowania: `Roads/skrzyzowanie_*_compiled.mesh`, `Skrzyzowania.con`, `Editor/skrzyzowania_map_edytor.json`
- rośliny: `Overgrowth/Overgrowth.raw` i `.con`, `Undergrowth.raw` i `.cfg`
- warstwy detalu: `Editor/GroundProperties.con`
- `Editor/polozenie_map_edytor.json`: współrzędne środka mapy
- pola: `objects/staticobjects/pola/<nazwa>/`, `Fields.con` i `run Fields.con` w części `Init.con` dla gry
- `Editor/pola_map_edytor.json`: kępy pól, żeby można je było dalej edytować

Poprzednia wersja każdego nadpisanego pliku trafia do `kopie_zapasowe/<mapa>/<data>/`.

## Dane geograficzne

Geoportal (GUGiK), Terrain Tiles (AWS), Sentinel-2 cloudless 2020 by EOX (licencja CC BY-NC-SA 4.0:
podaj źródło, bez użycia komercyjnego). Zdjęcia satelitarne poza Polską mają ok. 10 m na piksel.

Drogi i budynki: © autorzy OpenStreetMap, licencja ODbL (podaj źródło w opisie mapy). Zapytanie wysyła do serwera
Overpass tylko granice mapy.

## Testy

    .venv\Scripts\python -m pytest tests

Pliki `tests/gui_*.py` przechodzą przez okno programu. Podawaj im zawsze kopię mapy.

## Tłumaczenia

Teksty w kodzie są po polsku, w `_t("...")`, a angielskie leżą w `bf2map/lang/en.json`. Nowy język: skopiuj ten plik jako
`bf2map/lang/<kod>.json`, przetłumacz prawą stronę i dopisz kod do `LANGUAGES` w `bf2map/i18n.py`. `tests/test_i18n.py` pilnuje braków.

## Licencja

Kod edytora jest na licencji [MIT](LICENSE). Nie obejmuje ona plików Battlefield 2 i Project Reality ani danych map
(Geoportal, OpenStreetMap i inne źródła), które mają własne warunki.
