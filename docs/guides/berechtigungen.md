# Berechtigungen

Wer in der DLCDB was sehen und tun darf, ergibt sich aus drei Dingen:

1. der **Stufe** des Benutzerkontos (Benutzer, *Staff*, *Superuser*),
2. den **Berechtigungen** der Gruppen, in denen das Konto Mitglied ist,
3. den **Mandanten**, die sich aus diesen Gruppen ergeben.

Die Einrichtung Schritt für Schritt beschreibt [Erste Schritte](erste_schritte.md). Was eine Berechtigung freischaltet, zeigt die DLCDB selbst: auf der Seite jeder Gruppe.

## Benutzer und Personen

*Benutzer* melden sich an der DLCDB an, mit E-Mail-Adresse oder Benutzername, und arbeiten mit ihr: *Einstellungen › Benutzer*. Die DLCDB verschickt dabei keine Mail; ein Anfangspasswort gibt, wer das Konto anlegt, selbst weiter. Ein vergessenes Passwort setzt ein lokales Konto über *Passwort vergessen?* auf der Anmeldeseite per Mail neu; ein LDAP-Konto ändert es im Verzeichnis. Mit [LDAP](#ldap) entstehen Konten auch beim ersten Login.

*Personen* sind „Kunden“ der DLCDB, z.B. Menschen, denen ein Gerät ausgeliehen wird. Sie werden unter *Datenhaltung › Personen* gepflegt und haben nichts mit Benutzerkonten oder Berechtigungen zu tun.

## Drei Stufen: Benutzer, Staff, Superuser

| Stufe | Flag am Benutzer | Bedeutung |
|---|---|---|
| Benutzer | – | Arbeitet im Frontend und darf genau das, was die Berechtigungen seiner Gruppen erlauben. |
| Staff | *Mitarbeiter-Status* (`is_staff`) | Zusätzlich Zugang zum [Django-Admin](#django-admin); nur dann erscheinen auch die Menüpunkte, die dorthin führen. Auch dort gelten die Gruppen-Berechtigungen. |
| Superuser | *Administrator-Status* (`is_superuser`) | Hat implizit **alle** Berechtigungen, sieht also jeden Menüpunkt und jeden Statuswechsel. Geräte sieht auch ein Superuser nur in seinen [Mandanten](#mandanten). |

`./manage.py createsuperuser` setzt beide Flags, ein Superuser ist also immer auch Staff. Für die tägliche Arbeit ist keines der beiden Flags nötig; gesetzt werden sie im Django-Admin oder über LDAP.

:::{warning}
**Berechtigungen nie als Superuser testen.** Ob eine Gruppe das Richtige freischaltet, zeigt nur ein Testkonto **ohne** Superuser-Flag.
:::

## Gruppen und Berechtigungen

Berechtigungen werden **Gruppen** zugewiesen, nicht einzelnen Benutzern: *Einstellungen › Gruppen und Berechtigungen*. Die Seite einer Gruppe listet die Berechtigungen, die die DLCDB prüft, geordnet wie ihre Menüs und jede mit dem Menüpunkt, den sie freischaltet; dort werden auch ihre Mitglieder gesetzt. Welche Mandanten eine Gruppe sieht, wird unter *Einstellungen › Mandanten* angekreuzt; die Seite der Gruppe listet sie nur. Gruppenprofile, die die DLCDB mitbringt, sind ein Ausgangspunkt: Sie kreuzen ihre Berechtigungen an, auf *Neue Gruppe* wie auf der Seite einer Gruppe.

### LDAP

Ist die Anmeldung via LDAP eingeschaltet (*Einstellungen › LDAP*, nur für Superuser, siehe [Setup](../betrieb/setup.md#ldap)), gilt dieselbe Regel wie ohne LDAP: Die Gruppen eines Kontos bestimmen, was es darf und welche Geräte es sieht. Geteilt wird nur die Pflege:

- **LDAP entscheidet bei jedem Login,** wer sich anmelden darf, die Flags *Aktiv*, *Staff* und *Superuser* und wer Mitglied der gespiegelten Gruppen ist.
- **Die DLCDB entscheidet,** was eine Gruppe darf und welche Mandanten sie sieht.

Eine Änderung in LDAP wirkt deshalb erst beim nächsten Login, für Berechtigungen und Geräte zugleich. Bis dahin bleibt eine Sitzung, wie sie ist; Sitzungen laufen bis zu zwei Wochen.

Die Einstellungen im Einzelnen:

- **Benutzername** ist der Kontoname aus LDAP: `sAMAccountName` im Active Directory, `uid` bei OpenLDAP (Univention). Angemeldet wird mit ihm oder mit der E-Mail-Adresse (`mail`).
- **Anmelden** darf, wer Mitglied einer der LDAP-Gruppen ist, die *Einstellungen › LDAP* als *Anmeldegruppe*, *Staff-Gruppe* oder *Superuser-Gruppe* nennt.
- **Gruppen:** Es zählen nur die gespiegelten LDAP-Gruppen, angekreuzt unter *Einstellungen › Gruppen und Berechtigungen › LDAP-Gruppen*; ankreuzen darf, wer Gruppen anlegen und ändern und Benutzer ändern darf. Ein Haken legt die DLCDB-Gruppe mit dem Namen der LDAP-Gruppe an oder übernimmt die gleichnamige: Ihre Mitglieder setzt LDAP ab dem nächsten Login, auf der Seite der Gruppe sind Name und Mitglieder nur lesbar. Berechtigungen und Mandanten bekommt sie wie jede Gruppe. Jede andere LDAP-Gruppe gibt nichts, auch wenn eine DLCDB-Gruppe gleich heißt. Ein entfernter Haken nimmt die LDAP-Konten sofort aus der Gruppe; die Gruppe und ihre Konten mit Passwort bleiben.
- **Flags:** Mitglieder der Staff-Gruppe erhalten das Staff-Flag, Mitglieder der Superuser-Gruppe Staff- und Superuser-Flag. Alle Flags, auch *Aktiv*, werden bei jedem Login neu aus LDAP gesetzt: Ein deaktivierter Benutzer ist nach dem nächsten Login wieder aktiv, solange er in der LDAP-Gruppe ist. *Deaktivieren* in der DLCDB meldet ihn nur sofort ab; aussperren lässt er sich nur in LDAP.
- **Superuser** haben alle Berechtigungen, sehen Geräte aber auch mit LDAP nur über ihre Gruppen. Sollen sie Geräte sehen, die LDAP-Gruppe der Superuser unter *LDAP-Gruppen* ankreuzen und unter *Einstellungen › Mandanten* ihre Mandanten.
- **Passwort:** Ein Konto meldet sich über LDAP an oder mit einem Passwort der DLCDB, nicht mit beidem. Der erste Login über LDAP entfernt ein Passwort der DLCDB, und ein Konto ohne Passwort bekommt auf seiner Seite keins. Ein Konto mit Passwort, etwa ein Notzugang, meldet sich an LDAP vorbei an: Aussperren lässt es sich nur mit *Deaktivieren* in der DLCDB. Das gilt auch, wenn sein Passwort zugleich das LDAP-Passwort ist, denn die DLCDB prüft ihre eigenen Passwörter zuerst.

## Statuswechsel

Jeder Übergang im [Gerätelebenszyklus](../konzept.md) hat eine eigene Berechtigung; die Seite einer Gruppe listet sie unter *Gerät*. Das Menü *Neuer Zustand* auf der [Geräte-Detailseite](devices.md) bietet einen Übergang an, wenn er vom aktuellen Status aus zulässig ist **und** der Benutzer die Berechtigung hat. *Wiederherstellen* und *Wiedereingliedern* hat nach der Installation keine Gruppe: *Entfernt* ist damit ein Endzustand, bis jemand sie bewusst vergibt.

Eine Berechtigung schaltet nicht nur den Eintrag auf der Geräteseite frei, sondern auch die dahinterliegende Ansicht und deren Geräteauswahl. Wer z.B. nur *Gefunden* hat, findet im Menüpunkt *Umziehen* ausschließlich die als *nicht auffindbar* markierten Geräte – und kann genau diese wieder einem Raum zuordnen.

## Mandanten

Ein *Mandant* (im Code *Tenant*) ist eine organisatorische Einheit, die nur ihre eigenen Geräte verwaltet. Der Mandant hängt am **Gerät**; Records, Ausleihen und Lizenzen erben ihn über ihr Gerät, Dateien (QR-Codes, Anhänge, Import-Dateien) über ihr Objekt.

Welche Mandanten ein Benutzer sieht, ergibt sich aus seinen **Gruppen**: Ein Mandant gibt den Mitgliedern der ihm zugeordneten Gruppen Zugriff auf seine Geräte (*Einstellungen › Mandanten*).

- Ein Mandant → der Benutzer sieht nur dessen Geräte.
- Mehrere Mandanten → er sieht die Geräte **aller** dieser Mandanten.
- Kein Mandant → er sieht **keine Geräte** und kann keine anlegen; ein Hinweis auf jeder Seite sagt es. Das gilt auch für Superuser.

Mandanten vergeben **keine** Berechtigungen: Was ein Benutzer tun darf, bestimmen allein seine Gruppen, der Mandant nur, welche Geräte er dabei sieht. Eine Gruppe, die alle Mandanten sehen soll (z.B. Administratoren, IT, Revision), wird **jedem** Mandanten zugeordnet, auch jedem neu angelegten. Was Mandanten nicht einschränken, nennt die Mandanten-Übersicht.

### Geräte und Importe ohne Mandant

Ältere Geräte und Importe ohne Mandant erscheinen in keiner Liste, auch nicht für Superuser. Solange es sie gibt, zeigt die DLCDB allen, die sie zuordnen dürfen, auf jeder Seite den Hinweis *N Geräte ohne Mandant!* bzw. *N Importe ohne Mandant!*. Zum Zuordnen:

1. Dem Link *Mandant zuordnen?* folgen (Django-Admin, *Home › Mandanten › Mandanten*).
2. Den Ziel-Mandanten auswählen und die Aktion *Geräte und Importe ohne Mandant zuordnen* ausführen.
3. Die folgende Seite listet alle Geräte und Importe ohne Mandant. Was zu einem anderen Mandanten gehört, abwählen und bestätigen; für das Übrige die Schritte mit dessen Mandant wiederholen.

Die Aktion braucht das Staff-Flag und das Recht, Mandanten sowie Geräte bzw. Importe zu ändern; die Seite zeigt alles, was der Benutzer ändern darf, unabhängig von den eigenen Mandanten. Den Mandanten eines Imports nicht im Import-Formular des Django-Admins ändern: Speichern dort führt den Import erneut aus.

Reichen die Angaben auf der Bestätigungsseite nicht, alle Geräte einem **Zwischen-Mandanten** *Unassigned* (der IT-Gruppe zugeordnet) zuweisen und dann auf ihren Detailseiten dem richtigen Mandanten zuordnen. Den leeren Zwischen-Mandanten danach löschen.

## Beispiel: zwei Mandanten mit LDAP

Die IT verwaltet alle Geräte, die Bibliothek ihre Leihgeräte, der Einkauf die Lizenzen beider.

| LDAP-Gruppe | Mitglieder | in der DLCDB |
|---|---|---|
| `dlcdb` | alle, die sich anmelden dürfen | nur die Anmeldung (*Anmeldegruppe*) |
| `dlcdb-superuser` | Betrieb | Superuser (*Superuser-Gruppe* und *Staff-Gruppe*); Geräte nur über eine weitere Gruppe |
| `dlcdb-it` | IT | gespiegelt: *Tägliche Arbeit*, Mandanten *IT* und *Bibliothek* |
| `dlcdb-bibliothek` | Bibliothek | gespiegelt: *Tägliche Arbeit*, Mandant *Bibliothek* |
| `dlcdb-procurement` | Einkauf | gespiegelt: nur Lizenzen, Mandanten *IT* und *Bibliothek* |

Gespiegelt heißt: unter *LDAP-Gruppen* angekreuzt.

**In LDAP**

1. Gruppen anlegen:
   - `dlcdb`
   - `dlcdb-superuser`
   - `dlcdb-it`
   - `dlcdb-bibliothek`
   - `dlcdb-procurement`
2. Personen **direkt** aufnehmen (verschachtelte Gruppen zählen nicht), z.B.:
   - Bob, IT: `dlcdb`, `dlcdb-it`
   - Carla, Bibliothek: `dlcdb`, `dlcdb-bibliothek`
   - Erik, Einkauf: `dlcdb`, `dlcdb-procurement`

**In der DLCDB**, als Superuser aus der Installation:

3. LDAP einrichten, *Einstellungen › LDAP*: als *Anmeldegruppe* den DN von `dlcdb`, als *Staff-Gruppe* und *Superuser-Gruppe* den von `dlcdb-superuser`. *Test* mit Bobs Kontonamen zeigt, ob er sich anmelden darf und welche LDAP-Gruppen er hat; dann *Aktiviert* ankreuzen und speichern.
4. Mandanten anlegen, *Einstellungen › Mandanten › Mandant hinzufügen*:
   - `IT`
   - `Bibliothek`
5. Gruppen spiegeln, *Einstellungen › Gruppen und Berechtigungen › LDAP-Gruppen*: `dlcdb-it`, `dlcdb-bibliothek` und `dlcdb-procurement` ankreuzen. Das legt die Gruppen an, noch ohne Berechtigungen und Mandanten; ihre Mitglieder kommen mit dem nächsten Login.
6. Berechtigungen, *Einstellungen › Gruppen und Berechtigungen*, die Seite jeder Gruppe:
   - `dlcdb-it`: Gruppenprofil *Tägliche Arbeit*
   - `dlcdb-bibliothek`: Gruppenprofil *Tägliche Arbeit*
   - `dlcdb-procurement`: kein Gruppenprofil, nur *Record: Lizenz*: ansehen, hinzufügen, ändern
7. Mandanten, *Einstellungen › Mandanten*, ankreuzen:
   - `dlcdb-it`: *IT* und *Bibliothek*
   - `dlcdb-bibliothek`: *Bibliothek*
   - `dlcdb-procurement`: *IT* und *Bibliothek*
8. Prüfen, nicht als Superuser: Erik meldet sich an. Das Menü bietet *Lizenzen* mit den Lizenzen beider Mandanten, aber keine *Geräte*; nur die Kacheln der Startseite zählen auch Geräte.

**Im Alltag**

- Neue Person: in LDAP in `dlcdb` und eine Gruppe aufnehmen; das Konto entsteht beim ersten Login.
- Wechsel: in LDAP die Gruppe tauschen; das wirkt beim nächsten Login.
- Ausscheiden: in LDAP aus `dlcdb` nehmen und in der DLCDB *Deaktivieren*, das meldet sofort ab.

## Django-Admin

Die tägliche Arbeit läuft im Frontend. Der Django-Admin (*Einstellungen › Mehr › Staff-Bereich (Django-Admin)*) ist nur mit Staff-Flag erreichbar, und auch dort gelten die Gruppen-Berechtigungen. Gebraucht wird er noch für:

- die Flags *Staff* und *Superuser* und das endgültige Löschen eines Benutzers (löscht auch seine Einträge im Admin-Log),
- die Einträge der Seite *Einstellungen* mit dem Abzeichen *Staff*,
- [Geräte und Importe ohne Mandant](#geräte-und-importe-ohne-mandant) zuordnen und mehrere Geräte auf einmal einem anderen Mandanten (Aktion *Ausgewählte Geräte umziehen*),
- erzeugte Reports und den SAP-Import.

Nur Superuser dürfen, unabhängig von Berechtigungen, Stammdaten im Admin endgültig löschen und *aktivieren/deaktivieren* (Soft-Delete, siehe [Model](../betrieb/model.md#softdelete)).
