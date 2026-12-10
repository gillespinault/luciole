# Luciole² — firmware

Essaim de lumières de vélo pour M5Stack NanoC6 et carte Luciole v0 (quinze LED et batterie sur la carte), tous deux sur ESP32-C6 : ruban SK6812, ESP-NOW longue portée en diffusion, sans Wi-Fi station ni serveur. Les unités ne parlent qu'entre elles et tout est borné pour tenir en foule (milliers d'unités à portée radio).

Documentation du projet : wiki Outline, collection Luciole². Simulation d'un Critical Mass avec les mêmes règles : `../sim/index.html`. Installation par USB depuis le navigateur : `../web/`.

Deux numéros de version, indépendants : `L2_FW_VERSION` (le firmware, 8.2.1) et `L2_PROTO_VERSION` (le contrat radio, 1). Le contrat est décrit en bas de `main/luciole.h` et dans la page Architecture et protocole du wiki : canal, mode longue portée, cycle, format des trames, règles d'évolution. Une luciole déjà distribuée doit rester membre de l'essaim avec les firmwares futurs.

## Cartes et configuration

Un seul binaire par puce. Le brochage de chaque carte est une description dans `main/carte.c` (bouton, LED intégrée, ruban).

Le NanoC6 et la carte Luciole v0 ont la même puce, donc le même binaire : il reconnaît sa carte au démarrage, avant de piloter la moindre broche. Il interroge l'accéléromètre de la carte v0, sur deux broches qui ne sont reliées à rien sur un NanoC6. Si l'accéléromètre se tait, il regarde le pont de mesure de la batterie. La commande `carte` dit ce qui a été reconnu et pourquoi. Voir « Carte Luciole v0 » plus bas.

Le nombre de LED du ruban est une configuration en NVS (espace `luciole`, clé `leds`, 10 par défaut, 144 au plus), écrite par la commande série `leds N`, que la page « Régler ma luciole » envoie. L'installation par le site n'écrit pas la NVS : une mise à jour garde le nombre de LED, le nom et les réglages. Le courant est tenu par un limiteur par image : si l'image demande plus que `strip_peak_ma` (900 mA par défaut, estimation à `led_ma` par composante à fond), tout est atténué du même facteur. Le NanoC6 a un fusible réarmable de 1 A sur le 5 V, et le module prend ~110 mA ; une power bank d'au moins 1 A convient. Un cœur à pleine amplitude ne tire en moyenne que 10 à 25 % de son pic, l'autonomie n'est pas le facteur limitant.

Les réglages (couleur, arc-en-ciel, cœur, onde, débit de balises, plafond et courant du ruban : 13 paramètres) sont des variables modifiées en direct par la console et enregistrées en NVS sous leur nom de clé ; les valeurs par défaut restent celles de `luciole.h`. La page https://lucioles.limn-labs.xyz/luciole/ ne règle que la luminosité (`strip_max`) ; les autres se règlent par la console.

Console série (USB, 115200 bauds), une commande par ligne, réponses en JSON sur une ligne :

```
version              fw, carte, protocole, MAC, nombre de LED
carte                la carte reconnue et ce qui l'a fait reconnaître ; carte v0 : batterie, USB, charge, budget des LED
get                  tous les paramètres : [{"k","v","def","min","max","d"}, …]
get heart_bpb        un paramètre
set heart_bpb 4      applique et enregistre (refusé hors limites)
reset [heart_bpb]    retour au défaut, pour un paramètre ou tous
status               état complet : ensemble/seule, teinte, foule, bouton prêt, courant, voisines (RSSI, proche, teinte, état, âge)…
stream 500 | off     même état toutes les 500 ms (100 au moins)
log off | on         coupe ou rétablit le journal humain (utile pendant un flux)
leds [N]             nombre de LED ; avec N : enregistre et redémarre (refusé sur la carte v0, dont la rangée est soudée)
name [surnom]        surnom (7 caractères, ASCII, sans guillemet), enregistré et diffusé dans la balise (champ ajouté en fin, ignoré par les anciennes) ; « name - » l'efface
test white | off     essai du ruban : tout en blanc (non persistant, s'arrête seul après deux minutes)
onde                 lance une onde
clic                 un appui court sur le bouton : une onde, ou mon vote si la scène en est un
scene                la scène en cours et son décompte
scene equipes 3      lance une scène, et fait de cette luciole le maître : normale | equipes N (2 à 6) | vote | jauge [N crans, 10 par défaut]
scene maitre         reprend la scène en cours sans la changer (après un redémarrage du maître)
veille [on|off|toggle]   éteinte quand seule, comme un appui long (non persistant) ; sans argument : l'état
restart, help
```

Pendant un flux (`stream`), chaque événement d'onde sort aussi en JSON : `{"ev":"emit|heard|play|relay|skip|late","origin","id","hop","rssi","copies"}`. L'état comporte le surnom, le courant estimé du ruban (`ma`, après limiteur, et `limiter`, le facteur appliqué), `ready` (bouton armé) et, par voisine, le dernier écart de phase retenu (`ph`, ms).

## Console USB muette après un branchement

Sur l'ESP32-C6, il arrive qu'après un branchement la console USB ne sorte plus un octet alors qu'elle reçoit encore ses commandes. C'est un défaut ouvert du pilote d'ESP-IDF ([esp-idf #17432](https://github.com/espressif/esp-idf/issues/17432)), vu ici le 20 novembre et les 8 et 10 décembre 2026.

Mesure du 10 décembre sur un NanoC6 muet (8.2.0), par JTAG, sans le redémarrer. Le tampon d'émission était occupé (`EP1_CONF` = 0x0), l'interruption « tampon vide » armée (`INT_ENA` = 0xc) mais jamais levée (`INT_RAW` = 0xb303), et l'hôte envoyait bien ses trames. Une écriture de `WR_DONE` (1 dans `0x6000F004`) a fait sortir tout le journal en attente, lignes de démarrage en tête, et la console a répondu de nouveau. Ne pas lire `0x6000F000` pendant une telle mesure : cela consomme un octet reçu.

Depuis 8.2.1, `usb_tx_guard` (`main.c`) fait ce geste quand la file d'émission n'a pas fini de partir depuis une demi-seconde (`L2_USB_GUARD_US`).

Essai du même jour sur un NanoC6, avec un firmware d'essai où une commande débraye la garde. Un sommeil profond de 2 s coupe l'USB de la puce : à son réveil, l'ordinateur voit un nouveau branchement.

- Garde débrayée : 12 consoles muettes sur 63 réveils.
- Garde rembrayée à l'aveugle sur dix d'entre elles : le texte est sorti 0,52 à 0,54 s plus tard les dix fois, journal de démarrage en tête.
- Garde en service : aucune console muette sur 30 réveils.
- `restart` envoyé à l'aveugle à deux consoles muettes : elles sont reparties toutes les deux. C'est le recours de la page du maître pour les firmwares d'avant 8.2.1.
- Un redémarrage par les lignes série (DTR=0 puis RTS=1) ne reproduit pas le défaut : 0 sur 12.

Sous Linux, la première commande envoyée après un branchement peut se perdre pour une autre raison. À l'ouverture du port, le terminal renvoie un instant à la luciole son propre journal (écho), et ces octets restent dans sa ligne de commande. Les pages redemandent d'elles-mêmes ; à la main, commencer par une ligne vide.

`firmware/banc-v0` n'a pas la garde.

## Chien de garde

Tout passe par une seule boucle : le rendu, la radio, le bouton et, sur la carte v0, la surveillance de la batterie. Depuis 8.2.1 cette boucle est surveillée (`esp_task_wdt_add` dans `luciole_task`, `CONFIG_ESP_TASK_WDT_PANIC=y`). Si elle reste bloquée 5 s, la puce redémarre au lieu de rester figée. Essayé sur un NanoC6 avec une commande provisoire qui bouclait sans fin : redémarrage 5 s plus tard, console de nouveau lisible.

## Scènes (firmware 8)

Une luciole maître, celle qui reçoit une commande `scene` par USB, fait passer tout le groupe dans une scène. Une scène change la couleur de base et le rôle du bouton. Page de commande : `../web/maitre/` (Chrome sur Android ou sur ordinateur ; pas d'iPhone, dont les navigateurs n'ont pas accès à l'USB).

- Normale : le comportement décrit plus bas.
- Équipes : chaque luciole prend l'une de N couleurs (bleu, orange, vert, magenta, cyan, rouge), d'après le hachage de son identifiant et d'un tirage commun. Rien d'autre que le tirage n'est transmis. Le maître essaie des tirages jusqu'à équilibrer les lucioles qu'il entend. Le bouton lance une onde.
- Vote : ruban blanc tant qu'on n'a pas voté ; un appui : bleu, le suivant : orange, et ainsi de suite.
- Jauge : chaque appui allume un cran de plus du ruban (10 crans par défaut), puis les appuis redescendent jusqu'à zéro.

La scène (type, réglage, numéro, tirage, âge) voyage en fin de balise et en fin d'onde. Une luciole adopte la scène de numéro le plus récent qu'elle entend ; une luciole allumée après coup la prend à la première balise. Lancer une scène émet une onde, qui la porte à tout le groupe d'un coup. Rien n'est enregistré : au démarrage, une luciole prend la scène du groupe. Si le maître ne se fait plus entendre pendant `L2_SCENE_TTL_S` (10 minutes), la scène s'efface et les lucioles redeviennent normales.

Décompte des votes : chaque luciole garde une table (ticket, version, valeur) des 256 plus petits tickets qu'elle connaît, le ticket étant le hachage de l'identifiant et du tirage. Les votes voyagent par trois chemins : la balise de chaque luciole porte son vote ; au début de chaque temps du cycle commun, quelques lucioles rediffusent ce qu'elles viennent d'apprendre ; une luciole par créneau rediffuse une tranche de sa table, ce qui répare les trames perdues. Toute luciole peut donner le décompte, le maître est celle qu'on lit. Jusqu'à 256 lucioles il est exact, au-delà c'est un échantillon tiré au hasard. Une luciole qui redémarre retrouve son vote dans la table des autres. Étude : page « Vote décentralisé par propagation » du wiki.

État : `status` et `stream` portent `"scene":{"type","set","arg","epoch","seed","known","master","age","expired","mine","n","counts"}`. `type` est la scène qui s'applique, `set` celle qui a été lancée (elles diffèrent quand le maître a disparu). `counts` : pour les équipes, l'effectif de chacune parmi les lucioles entendues en direct ; pour le vote, [pas voté, bleu, orange] ; pour la jauge, [pas voté, cran 0, …, cran N].

Les lucioles du firmware 7 ignorent tout cela et restent des lucioles normales dans le groupe.

Limites connues : rien n'est authentifié, toute luciole qui reçoit `scene` par USB devient maître ; une luciole éteinte pendant un vote reste comptée jusqu'à la scène suivante ; les relais des votes n'ont été essayés que sur l'ordinateur (voir « Simulation »), les lucioles disponibles étant toutes à portée les unes des autres.

## Simulation

`python3 simulation/essai.py` compile `main.c` tel quel avec un faux ESP-IDF (`simulation/faux_idf.h`, `simulation/sim.c`) et le fait tourner sur l'ordinateur, une copie par luciole, avec une radio qui perd des trames. La carte est simulée aussi : un NanoC6, ou une carte v0 dont le banc dicte la batterie, l'USB et le chargeur. Dix essais : la carte v0 et ses règles d'énergie (`v0`), tenue de « ensemble » sous 20 et 30 % de pertes, onde et retour à l'ambre (réglage à 0), arc-en-ciel qui bat (`arcenciel`), équipes équilibrées, vote et jauge à 20, vote de proche en proche sur une ligne de 12, jauge à 60, disparition du maître. `-v` affiche le journal des lucioles. Le banc ne dit rien de la vraie radio ni des pilotes.

## Comportement (firmware 8, scène normale)

Deux états et une horloge partagée. Rien d'autre n'est affiché, parce que rien d'autre n'est comparable entre deux vélos à dix mètres, de nuit : l'instant et la couleur. Pixel 0 à gauche (côté connecteur Grove).

- Seule : arc-en-ciel linéaire sur toute la longueur, qui défile de gauche à droite (`L2_RAINBOW_FLOW` tours/s), luminosité fixe `L2_RAINBOW_B`. Rien ne bat.
- Ensemble : dès qu'une voisine est entendue régulièrement (on reçoit plus de `L2_NEAR_ENTER` = 70 % de ses balises, et elle cesse de compter sous `L2_NEAR_LEAVE` = 25 % seulement, depuis 8.0.0 : entrer est strict, sortir est lent, sinon deux lucioles qui perdent une balise sur cinq retombaient en arc-en-ciel plusieurs fois par heure ; le taux est une moyenne glissante sur le compteur de la balise, chaque numéro sauté étant une balise perdue, et une voisine à côté devient régulière en 8 balises environ, soit 4 s en petit groupe ; depuis 7.2.0, plus de seuil de signal : le RSSI varie de 10 dB d'un instant à l'autre, et au bord de la portée une balise sur dix passe, ce qui faisait clignoter l'état au rythme des balises d'une luciole lointaine), le ruban garde son arc-en-ciel qui défile, et sa luminosité bat le cœur du groupe : `L2_HEART_BPB` battements par cycle commun de 2,5 s (3 = 72 bpm), forme « lub-dub » (attaque nette, décroissance en 120 ms, deuxième coup à 60 %), repos à `L2_HEART_FLOOR`. Un nombre entier de battements par cycle garde toutes les lucioles alignées sans horloge absolue. On reste ensemble tant qu'une voisine régulière a été entendue depuis moins de 10 s (ou 2,5 intervalles de balise, en foule). Fondu d'une seconde entre les deux états.
- Couleur quand on est ensemble : l'arc-en-ciel continue de défiler et le cœur fixe sa luminosité. Le battement est commun au groupe ; le défilement reste propre à chaque luciole. Jusqu'en 8.1.0 le ruban était ambre (`L2_BASE_HUE`) ; ce rendu, gardé comme réglage `heart_rainbow` en 8.2.0, est retiré en 8.2.1. La balise porte encore la teinte ambre et l'onde évite les couleurs voisines, pour les lucioles restées à une version plus ancienne.
- Onde : un appui court sur le bouton fait traverser le ruban par un front blanc (`L2_WAVE_SWEEP_US`), puis la couleur de l'onde s'efface avec des paillettes (`L2_WAVE_TRAIL_US`, 4,5 s) et le rendu d'avant revient : 5 s en tout. L'onde porte une teinte tirée au hasard à plus de 60° de la couleur de base, et gagne tout le groupe (inondation, ci-dessous). Période réfractaire : tant qu'une animation dure, qu'elle vienne de moi ou d'une autre, le bouton est ignoré. Une onde entendue pendant le front (0,5 s) ne change que la couleur ; pendant la traînée, elle relance l'animation (une voisine dont l'animation finit 100 ms après la mienne doit jouer l'onde que je viens de lancer).
- Veille : un appui long (800 ms, `L2_BUTTON_LONG_MS`) bascule la luciole seule entre éteinte et allumée (fondu de 0,5 s). Ensemble, elle bat quand même, et se rendort quand le groupe s'éloigne ; une onde reste visible en veille. Pas enregistré : allumée au démarrage. Commande `veille`, état dans `status`.
- Balises : une par temps quand on est peu ; en foule, chacune ralentit pour que le canal reste autour de `L2_BEACON_CHANNEL_RATE` trames/s en tout. Voisines oubliées après 10 s ou 2,5 intervalles de balise. La balise annonce `density` = voisines proches et `coh` = 255 ensemble, 0 seule (une luciole 6.x la lit comme une cohésion pleine ou nulle).
- LED intégrée : copie le pixel central tant que le bouton est prêt, s'éteint pendant la période réfractaire, veilleuse quand le ruban est noir. LED bleue (NanoC6) : un éclair à chaque battement.

Contrat radio v1 : une trame est acceptée si sa version est au moins la plus ancienne lisible et si elle est au moins aussi longue que le type connu ; le reste est ignoré. Les unités des firmwares 3 à 5 (anciens numéros de protocole) ne sont plus entendues : elles n'ont jamais été distribuées. Les 6.x s'entendent avec les 7.x : mêmes trames, mêmes champs.

### Inondation

Sans accusé ni destinataire. Appui → je joue tout de suite, j'adopte la couleur et je diffuse (origine, id, saut 0, teinte). Première copie entendue → j'adopte la couleur, je joue si rien n'est en cours, et je rediffuse une fois (saut + 1) dans un délai au hasard de 0 à `L2_WAVE_JITTER_US` (150 ms), sauf si j'ai déjà entendu `L2_WAVE_SUPPRESS` copies : mes voisines s'en sont chargées. Dédoublonnage par (origine, id) sur `L2_WAVE_RECORDS` ondes, `L2_WAVE_MAX_HOP` sauts au plus, une rediffusion par 200 ms par unité, rediffusion en retard de 2 s abandonnée. Un voisin direct joue l'onde ~15 ms après l'appui ; chaque saut coûte ~50 à 100 ms.

Simulation du 3 novembre (1000 lucioles sur un peloton de 2 km, portée 250 m, collisions ALOHA, balises et rafales d'ondes comprises) : chaque onde atteint 100 % des lucioles en 0,25 à 0,35 s avec 62 à 67 trames, contre 10 à 17 s avec l'ondulation étalée ; pic de charge des ondes 29 % du canal pendant la rafale, balises 30 %. La période réfractaire borne le débit d'ondes de tout un groupe connecté à une par 5 s, quelle que soit sa taille (3,5 s lors de cette simulation).

### Foule et balises

La taille de la foule est le nombre d'émettrices distinctes entendues sur 20 à 40 s (bitmap de hachage, `L2_CROWD_BITS`). Une balise reçue suffit à compter : l'estimation ne s'effondre pas quand les collisions montent, contrairement à un débit entendu. Intervalle = max(un temps, foule / `L2_BEACON_CHANNEL_RATE`), plafonné à 30 s. À 1000 unités à portée : une balise toutes les 17 s par unité, voisines gardées 67 s.

Réglages dans `main/luciole.h`. Anciennes versions : historique git.

## Compiler et flasher

```bash
./flash.sh                 # une seule luciole branchée (NanoC6 ou carte v0) : port détecté
./flash.sh /dev/ttyACM1    # port explicite
./flash.sh --all --no-build --watch 30
```

Le script arrête le conteneur `limn-adopt-bridge` pendant le flash (il tient les ports série) et le relance ensuite. Ne jamais toucher `/dev/ttyACM0` (dongle Zigbee).

À la main :

```bash
source ~/esp/esp-idf-v5.5/export.sh
idf.py set-target esp32c6 build
idf.py -p /dev/ttyACM1 flash monitor
```

Table de partitions `partitions.csv` : NVS à 0x9000 (nombre de LED, nom, réglages), application de 3 Mo à 0x10000.

## Carte Luciole v0

La carte v0 est prise en charge depuis la version 8.1.0. Elle a été essayée le 10 décembre 2026 sur l'unité `3170`, sous USB, avec une cellule, à côté d'un NanoC6 : reconnaissance des deux cartes, ondes dans les deux sens, équipes, vote, jauge.

Ne mettez jamais sur une carte v0 un binaire d'avant la 8.1.0 : il pousse GPIO19 contre la sortie du chargeur.

Ce qui change sur cette carte :

- Le ruban est la rangée de quinze LED soudées, de D1 (pixel 0, côté module radio) à D15 (côté USB). La configuration `leds` n'y change rien.
- Le bouton est SW3, au dos, côté USB. Il n'y a ni LED intégrée ni LED bleue.
- Le port Grove ne sert pas encore : il reste au repos, et un ruban branché dessus reste éteint.
- L'accéléromètre ne sert qu'à reconnaître la carte.

L'alimentation suit des règles, écrites dans `main/carte_v0.h` et déroulées par l'essai `v0` de la simulation. Leurs seuils sont prudents et n'ont pas encore été mesurés sur une carte.

- La batterie se lit avant d'allumer la radio. Sur cellule seule et sous 3,5 V, la carte n'allume rien et dort jusqu'au retour de l'USB.
- En marche, sous 3,5 V pendant une minute sur cellule seule, elle éteint tout et dort de même. Le réveil se fait en branchant l'USB.
- Le courant des LED a un budget, que le limiteur par image applique. Sur batterie : 378 mA au-dessus de 3,7 V, puis moins quand la tension baisse (150 mA à 3,5 V). Sous USB : 378 mA si la source annonce 1,5 A ou plus, 150 mA sinon. Un câble USB-A vers USB-C annonce toujours 0,5 A.
- Une LED n'est jamais à plus de 70 % en blanc : c'est la limite de sa fiche.
- La luciole éclaire pendant la charge. La charge reste lente (0,4 A).
- La charge est arrêtée si la batterie est encore sous 3,0 V après 30 minutes, ou après 10 heures de charge de suite. Elle est rendue au retrait de l'USB.

La commande `status` ajoute `"bat":{"mv","usb","chg","cc","budget","stop"}` : tension de la batterie, USB présent, charge en cours, courant annoncé par la source, budget des LED, arrêt de la charge par la garde.

Limites connues :

- La carte n'a pas d'interrupteur, et l'appui long ne fait que la veille : la radio reste allumée. Une carte laissée sur batterie marche jusqu'à 3,5 V, puis dort.
- La tension lue reste à vérifier au multimètre. Le 10 décembre, la carte `3170` lisait 4,02 V avec ce firmware, et 4,09 V une demi-heure plus tôt avec le programme d'essai de la carte. L'écart n'est pas expliqué.
- Sous USB et sans cellule, la tension lue est celle de la sortie du chargeur : elle ne veut rien dire.
- Le sommeil profond et le réveil par l'USB n'ont pas encore été essayés sur une carte. La marche sur cellule seule non plus.

## Lire la console

Une ligne par cycle :

```
I (29465) luciole: cycle | decalage=3254 ms | teinte=167 ensemble (2 regulieres) | foule 4, balises 7.5/s, intervalle 0.5 s | ruban 143 mA | 0260:-63dBm/165* 5bdc:-47dBm/165*
```

`teinte` est la teinte courante en degrés, `foule` le nombre d'émettrices distinctes entendues, `intervalle` l'espacement de mes balises, `ruban` le courant estimé ; après le deux-points de chaque voisine : RSSI et teinte annoncée, `*` = proche (nous met ensemble), `(loin)` = entendue mais hors table.

Ondes :

```
I (12345) luciole: Luciole² 1414 | fw 6.0.0 | carte M5NanoC6 | protocole 1 (min 1) | canal 1 | 5 temps x 500 ms | teinte propre 111 | ruban 10 LED, plafond 120/255
I (12345) luciole: bouton : onde #3 emise, teinte 164 -> 350
I (12360) luciole: onde 1414#3 entendue de 1414 (saut 0, -52 dBm)
I (12400) luciole: onde 1414#3 : lecture (saut 0, proximite 0.96)
I (14900) luciole: onde 1414#3 : rediffusee (saut 1, 1 copies)
I (14950) luciole: onde 1414#3 : pas rediffusee (3 copies, saut 0)
```

`decalage` est la correction de phase accumulée. Quand plusieurs unités sont allumées, il doit se stabiliser.

## Mesures

9 octobre 2026, deux unités en intérieur, mode normal :

- RSSI à quelques mètres : -68 à -89 dBm.

12 octobre 2026, longue portée (`L2_LONG_RANGE`), 20 dBm :

- Quelques centimètres sur le hub : -36 à -69 dBm selon la paire (orientation des antennes).
- 7,5 m en intérieur : -87 à -97 dBm.
- Latence balise construite → callback de réception : environ 3 ms.
- Verrouillage de phase : moins d'une seconde. Écart résiduel : 0 à 2 ms.

13 octobre 2026, hub, cinq unités :

- Paire la plus faible : -76 à -89 dBm (1414 et ad84, aux deux bouts du hub). D'où `L2_RSSI_NEAR` -80 : à ce niveau on est collées, proximité pleine.
