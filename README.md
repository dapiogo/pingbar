# 🔔 Pingbar

**Jira, Bitbucket, meetingi z Outlooka i Slack w jednej ikonce na pasku menu Maca.**
Natywne powiadomienia macOS, żeby nie przegapić meetingu, PR-a do review ani komentarza w tasku.

```
🔔 PR 2 · 9m Daily
```
*Na pasku menu: 2 PR-y czekają na Twoje review, za 9 minut masz Daily.*

---

## Co potrafi

| Źródło | Powiadomienia | W menu |
|---|---|---|
| 📅 **Outlook** | 5 min i 1 min przed meetingiem, kliknięcie otwiera Teams/Zoom | meetingi na 3 dni z datą („Dziś 14:00–14:30”, „Jutro 9:30”), organizator, przycisk **Dołącz** |
| 👀 **Bitbucket: review** | nowy PR, w którym jesteś reviewerem | PR-y, których **jeszcze nie zatwierdziłeś** |
| 🚀 **Bitbucket: Twoje PR-y** | nowe komentarze, ✅ approve, ⚠️ request changes | kto zatwierdził, kto prosi o zmiany, liczba komentarzy |
| 📋 **Jira** | nowy task dla Ciebie, zmiana statusu, komentarz (od kogoś innego) | Twoje otwarte taski ze statusem |
| 💬 **Slack** *(opcjonalnie)* | wzmianka `@Ty` albo wiadomość prywatna (DM) | ostatnie wzmianki i DM-y |

Każda pozycja w menu ma podmenu z opcjami **Otwórz** i **✓ Zrobione – ukryj**. Ukryta pozycja znika i wraca sama tylko wtedy, gdy coś się w niej zmieni (np. ktoś skomentuje PR). Ukryty meeting nie wysyła już przypomnień. **Pokaż ukryte** przywraca wszystko.

---

## Instalacja (ok. 5 minut)

**Wymagania:** macOS 12 lub nowszy i Python 3.9+. Jeśli w Terminalu brakuje `python3`, wpisz `xcode-select --install`. Zalecany jest też [Homebrew](https://brew.sh): dzięki niemu kliknięcie w powiadomienie otwiera link.

**Przygotuj wcześniej** (instrukcje są niżej):
1. token Jiry,
2. token Bitbucket,
3. *(opcjonalnie)* link ICS do kalendarza Outlook.

Potem:

```bash
git clone <ADRES-TEGO-REPO> pingbar
cd pingbar
bash install.sh
```

Instalator po kolei:
1. pyta o mail i adresy (Jira, workspace i repozytoria Bitbucket; domyślne wartości dla zespołu są w `config.example.json`),
2. prosi o wklejenie tokenów i **od razu sprawdza, czy działają**,
3. ustawia autostart po zalogowaniu,
4. na koniec pokazuje diagnostykę wszystkich połączeń.

Instalator możesz uruchamiać wiele razy. Pyta tylko o to, czego jeszcze brakuje.

> **Przy wklejaniu tokenu nic nie widać i tak ma być.** Wklej (Cmd+V) i wciśnij Enter.

---

## Tokeny

Oba tokeny tworzysz na stronie **https://id.atlassian.com/manage-profile/security/api-tokens**.

### Token Jiry
1. Kliknij **Create API token with scopes**.
2. Wpisz nazwę (np. `pingbar-jira`) i ustaw datę wygaśnięcia (np. za rok).
3. Jako aplikację wybierz **Jira**.
4. Zaznacz zakresy **`read:jira-work`** i **`read:jira-user`**.
5. Kliknij **Create**, potem przycisk **Copy**.

> Zwykły token (**Create API token**, bez zakresów) też zadziała, jeśli Twoja firma na to pozwala. Pingbar sam rozpozna rodzaj tokenu. Jeśli zwykły token daje błąd 401, użyj tokenu z zakresami.

### Token Bitbucket
1. Kliknij **Create API token with scopes**.
2. Jako aplikację wybierz **Bitbucket**.
3. Zaznacz zakresy **`read:user:bitbucket`**, **`read:repository:bitbucket`** i **`read:pullrequest:bitbucket`**.
4. Kliknij **Create**, potem **Copy**.

### ⚠️ Pułapki przy wklejaniu
- **Kopiuj przyciskiem „Copy”**, nie zaznaczaj tokenu myszką, bo łatwo coś uciąć.
- **Nie zapisuj tokenów ręcznie komendą** `security add-generic-password ... -w` z samym `-w` na końcu. Okienko z pytaniem o hasło **ucina tekst po 128 znakach**, a token jest dłuższy. Używaj **`pingbar set`**: nie ma tego limitu i od razu sprawdza token.
- **Uważaj na schowek.** Najpierw uruchom komendę, a dopiero gdy zapyta, skopiuj token i go wklej. Jeśli skopiujesz komendę po tokenie, w schowku zostanie komenda.

Zmiana tokenu w dowolnym momencie (otwórz **nowe** okno Terminala):
```bash
pingbar set jira
pingbar set bitbucket
```

---

## Kalendarz Outlook

### Sposób 1 (zalecany): link ICS
Nie wymaga żadnych uprawnień macOS i działa od razu.

1. Otwórz **https://outlook.office.com** i zaloguj się kontem służbowym.
2. Kliknij ⚙️ **Ustawienia → Kalendarz → Kalendarze udostępnione**.
3. W sekcji **Opublikuj kalendarz** wybierz swój kalendarz i opcję **„Może wyświetlać wszystkie szczegóły”**, potem kliknij **Opublikuj**.
4. Pojawią się dwa linki. Kliknij link **ICS** i wybierz **Kopiuj łącze**. Link musi kończyć się na `calendar.ics`, a nie `calendar.html`.
5. W Terminalu wpisz `pingbar set ics` i wklej link.

> 🔒 **Link ICS traktuj jak hasło.** Każdy, kto go ma, widzi Twój kalendarz. Pingbar trzyma go w pęku kluczy macOS (Keychain).
>
> Świeżo opublikowany link czasem przez kilka minut zwraca błąd. Wtedy odczekaj chwilę i wpisz `pingbar doctor`.

### Sposób 2: systemowy Kalendarz macOS
Jeśli Twoja firma zablokowała publikowanie kalendarza, dodaj konto Outlook do aplikacji **Kalendarz** (Kalendarz → Ustawienia → Konta → Microsoft Exchange). Pingbar spróbuje go odczytać. macOS nie zawsze pozwala na to aplikacjom działającym w tle. Jeśli w menu zobaczysz „brak dostępu”, sprawdź **Ustawienia systemowe → Prywatność i ochrona → Kalendarze**.

---

## Slack (opcjonalnie)

1. Wejdź na **https://api.slack.com/apps** i wybierz **Create New App → From a manifest**, a potem swój workspace.
2. Na zakładce **YAML** wklej zawartość pliku [`slack-app-manifest.yml`](slack-app-manifest.yml) i kliknij **Next → Create**.
3. Wejdź w **Install App → Install to Workspace → Allow**. Jeśli zobaczysz **Request to Install**, workspace wymaga zgody admina Slacka.
4. Skopiuj **User OAuth Token** (zaczyna się od `xoxp-`).
5. Wpisz `pingbar set slack` i wklej token. Slack włączy się sam.

Aplikację Slack może utworzyć jedna osoba w zespole. Wtedy pozostali tylko ją instalują (krok 3) i każdy kopiuje swój własny token `xoxp-`.

---

## Komendy

Komendy działają w **nowym** oknie Terminala po instalacji.

| Komenda | Co robi |
|---|---|
| `pingbar doctor` | 🩺 sprawdza wszystkie połączenia i mówi, co jest nie tak |
| `pingbar set jira` / `bitbucket` / `ics` / `slack` | zapisuje token albo link i od razu go testuje |
| `pingbar config` | otwiera plik konfiguracji |
| `pingbar restart` | uruchamia aplikację ponownie (np. po zmianie konfiguracji) |
| `pingbar start` / `stop` | włącza / wyłącza aplikację |
| `pingbar logs` | log na żywo (Ctrl+C kończy) |
| `pingbar update` | pobiera nową wersję z GitHuba i instaluje |
| `pingbar uninstall` | usuwa wszystko |

---

## Konfiguracja

Plik: `~/.config/pingbar/config.json`. Otworzysz go komendą `pingbar config`, a po zmianach wpisz `pingbar restart`.

| Klucz | Opis | Przykład |
|---|---|---|
| `email` | mail konta Atlassian | `"jan.kowalski@firma.com"` |
| `jira_site` | adres Jiry | `"https://firma.atlassian.net"` |
| `jira_jql` | które taski śledzić | `"project = AC AND assignee = currentUser()"` |
| `jira_notify_status_changes` | powiadamiać o zmianie statusu | `true` |
| `jira_notify_comments` | powiadamiać o komentarzach | `true` |
| `bitbucket_workspace` | z adresu `bitbucket.org/<workspace>/<repo>` | `"firma"` |
| `bitbucket_repos` | obserwowane repozytoria | `["backend", "frontend"]` |
| `meeting_reminder_minutes` | kiedy przypominać o meetingu | `[10, 2]` |
| `menu_bar_show_next_meeting` | pokazywać najbliższy meeting na pasku | `true` |
| `poll_seconds` | jak często sprawdzać Jirę, Bitbucket i Slacka (min. 30) | `90` |
| `jira_enabled`, `bitbucket_enabled`, `calendar_enabled`, `slack_enabled` | włącz / wyłącz źródło | `true` / `false` |

**Dla zespołu:** wpisz swoje domyślne wartości (adres Jiry, workspace, repozytoria) w `config.example.json`. Instalator zaproponuje je każdemu, kto instaluje.

---

## Rozwiązywanie problemów

Zacznij od **`pingbar doctor`**. Pokaże, co nie działa, i podpowie, co zrobić.

| Objaw | Przyczyna | Rozwiązanie |
|---|---|---|
| **Jira: 401 Unauthorized** | zwykły token zablokowany w firmie, albo token ucięty | utwórz token **z zakresami** (patrz wyżej) → `pingbar set jira` |
| Token ma **dokładnie 128 znaków** | zapisany ręcznie komendą `security … -w` | `pingbar set jira` (albo `bitbucket` / `ics`) |
| **Kalendarz: 400 Bad Request** | link HTML zamiast ICS, ucięty link albo świeża publikacja | skopiuj link **ICS** jeszcze raz → `pingbar set ics`, ewentualnie odczekaj kilka minut |
| **Kalendarz: Invalid URL** | zamiast linku zapisało się coś innego (np. komenda ze schowka) | `pingbar set ics` |
| **Kalendarz: brak dostępu** | brak linku ICS, a macOS nie dał dostępu do Kalendarza | dodaj link ICS: `pingbar set ics` |
| **Bitbucket: 401/403** | brak któregoś z 3 zakresów tokenu | nowy token z zakresami → `pingbar set bitbucket` |
| **Bitbucket: 404** | literówka w workspace albo nazwie repozytorium | `pingbar config` → popraw `bitbucket_workspace` / `bitbucket_repos` |
| Sekcja Bitbucket jest pusta zaraz po starcie | pierwsze odświeżanie jeszcze trwa | odczekaj chwilę, przy „Odśwież teraz” pojawi się godzina |
| Nie widać powiadomień | macOS je wyciszył | Ustawienia systemowe → Powiadomienia → **terminal-notifier** (albo **Edytor skryptów**) → Zezwalaj |
| Kliknięcie w powiadomienie nic nie otwiera | brak `terminal-notifier` | `brew install terminal-notifier` |
| `pingbar: command not found` | stare okno Terminala | otwórz **nowe** okno albo użyj `~/.pingbar/bin/pingbar` |
| Po instalacji nie ma powiadomień o starych rzeczach | tak ma być | pierwsze sprawdzenie zapamiętuje stan, powiadomienia przychodzą przy kolejnych zmianach |
| Brak ikonki 🔔 | aplikacja nie działa | `pingbar restart`, potem `pingbar logs` |

---

## Bezpieczeństwo

- Tokeny i link ICS są w **pęku kluczy macOS** (Keychain, usługa `pingbar`), a nie w plikach ani w repozytorium.
- Tokeny potrzebują tylko uprawnień **do odczytu**. Pingbar niczego nie zmienia w Jirze, Bitbuckecie ani Slacku.
- Pingbar łączy się tylko z API Atlassian, Slackiem i Twoim linkiem ICS. Nie wysyła danych nigdzie indziej.

## Gdzie co leży

| Co | Gdzie |
|---|---|
| aplikacja | `~/.pingbar/` |
| konfiguracja, stan, log | `~/.config/pingbar/` |
| autostart | `~/Library/LaunchAgents/com.pingbar.agent.plist` |
| sekrety | pęk kluczy macOS (Keychain), usługa `pingbar` |

## Aktualizacja i odinstalowanie

```bash
pingbar update       # git pull + install.sh (tokeny i konfiguracja zostają)
pingbar uninstall    # usuwa aplikację, autostart i tokeny
```
