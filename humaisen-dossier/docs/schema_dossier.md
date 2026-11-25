# Schéma du Dossier Projet HUMAISEN

*Livrable « schéma du dossier » demandé par le partenaire — partie IA, personne 3b.*
*Les images SVG du dossier [`schemas/`](schemas/) reprennent les mêmes diagrammes pour un rapport ou une présentation.*

Un dossier n'est pas une conversation unique : le client revient avec d'autres
questions, d'autres HumAI interviennent. Le dossier doit rester lisible et
permettre à un nouveau HumAI de **reprendre sans faire répéter le client**.

## 1. Le dossier dans le temps

Question → échange → compte rendu (CR) → nouvelle question → intervention d'un 2e HumAI.

![Le dossier dans le temps](schemas/1_dossier_dans_le_temps.svg)

```mermaid
flowchart TB
    D[("Dossier Projet<br/>client · besoin initial · consentements")]

    subgraph BA["Branche « Trésorerie »"]
        direction TB
        Q1["Q1 · première question du client"] --> E1(["Échange 1<br/>avec le HumAI A"])
        E1 --> CR1[/"CR 1 · validé et publié<br/>(une correction = version 2, l'ancienne reste)"/]
        CR1 -. "le client revient" .-> Q2["Q2 · nouvelle question<br/>rattachée à Q1"]
        Q2 --> E2(["Échange 2<br/>avec le HumAI A"])
        E2 --> CR2[/"CR 2 · validé et publié"/]
    end

    subgraph BB["Branche « Recrutement »"]
        Q3["Q3 · nouveau sujet<br/>= nouvelle branche"]
    end

    D --> Q1
    D --> Q3
    P[["Pièces<br/>bilan, contrat…"]] -.- Q1
    P -.- Q2

    HB(("HumAI B<br/>prend le relais")) --> V
    CR1 ==> V
    CR2 ==> V
    Q3 ==> V
    V["Vue de reprise<br/>résumé · CR publiés · questions ouvertes<br/>· liens vers pièces et CR d'origine<br/>(filtrée par les droits du HumAI B)"]
```

## 2. Rattacher une nouvelle question

La nouvelle question est comparée à **toutes** les questions du dossier, toutes
branches confondues. Chaque question précédente est représentée par son texte
**et** l'essentiel du CR publié qui y répond (une question de suite reprend souvent
une recommandation du CR). En cas de doute, l'outil **propose** et le HumAI décide.

![Rattacher une nouvelle question](schemas/2_rattachement.svg)

```mermaid
flowchart TB
    N["Nouvelle question du client"] --> S["Similarité avec chaque question précédente<br/>(question + CR publié qui y répond)"]
    S --> B{"Meilleur score<br/>≥ 0,40 ?"}
    B -- non --> NB["Nouvelle branche<br/>(nouveau sujet)"]
    B -- oui --> M{"La meilleure branche se détache-t-elle<br/>d'au moins 0,25 de l'option suivante ?"}
    M -- oui --> A["Rattachée automatiquement<br/>(lien « suite » accepté)"]
    M -- non --> H["Proposé au HumAI :<br/>liens possibles + option « nouvelle branche »"]
    H --> HD{"Décision du HumAI"}
    HD -- "suite de Qx" --> A2["Rattachée à Qx<br/>(même dans une autre branche)"]
    HD -- "nouveau sujet" --> NB
    A -. "une autre branche nettement liée" .-> VA["Lien « voir aussi » proposé au HumAI"]
```

Seuils calibrés sur des cas de test (`eval/evaluer.py`) : aucun rattachement automatique
faux sur les 24 cas, et le HumAI peut toujours corriger un rattachement.

## 3. Structure interne

![Structure interne du dossier](schemas/3_structure.svg)

```mermaid
erDiagram
    DOSSIER ||--o{ INTERVENANT : "HumAI et droits"
    DOSSIER ||--o{ BRANCHE : "sujets"
    DOSSIER ||--o{ QUESTION : ""
    BRANCHE ||--o{ QUESTION : "regroupe"
    QUESTION ||--o{ LIEN_QUESTION : "suite / voir aussi"
    DOSSIER ||--o{ ECHANGE : ""
    ECHANGE }o--o{ QUESTION : "aborde"
    ECHANGE ||--o{ COMPTE_RENDU : "produit"
    COMPTE_RENDU }o--o{ QUESTION : "répond à"
    COMPTE_RENDU |o--o| COMPTE_RENDU : "nouvelle version de"
    DOSSIER ||--o{ PIECE : ""
    PIECE }o--o| QUESTION : "jointe à"
    PIECE }o--o| ECHANGE : "jointe à"
    DOSSIER ||--o{ RESUME_DOSSIER : "historique"

    DOSSIER {
        text id
        text client_id
        text titre
        text description
        bool consentement_reprise
    }
    INTERVENANT {
        text humai_id
        text role "referent / reprise / ponctuel"
        int_array branches "NULL = tout le dossier"
        bool voir_transcripts
        timestamptz fin
    }
    BRANCHE {
        int id
        text titre
    }
    QUESTION {
        int id
        int branche_id "NULL si à rattacher"
        text texte
        text etat_rattachement
    }
    LIEN_QUESTION {
        text type "suite / voir_aussi"
        text statut "propose / accepte / refuse"
        text origine "auto / humai"
        real score
    }
    ECHANGE {
        int id
        text humai_id
        text transcript_ref
    }
    COMPTE_RENDU {
        int id
        int version
        text statut "brouillon ... publie"
        jsonb contenu "format 3a"
        text valide_par
    }
    PIECE {
        text nom
        text visibilite "dossier / restreinte"
    }
    RESUME_DOSSIER {
        int version
        jsonb parties "une par branche"
    }
```

| Élément | Rôle | Remarques |
|---|---|---|
| **Branche** | Un sujet du dossier (« Trésorerie », « Recrutement »). | Créée automatiquement ou par le HumAI, renommable. |
| **Question** | Ce que le client demande. | Statut *ouverte / réponse partielle / répondue / close* déduit des CR publiés. |
| **Lien** | Relie une question à une précédente. | *suite* (même fil) ou *voir aussi* (autre branche) ; *proposé* tant que le HumAI n'a pas tranché. |
| **Échange** | Une consultation client–HumAI. | Référence le rendez-vous et le transcript (personne 1). |
| **CR** | Produit par le module CR (personne 3a). | Pointe vers son échange et ses questions ; seules les versions publiées comptent. |
| **Pièce** | Document joint. | Peut être *restreinte* à certains HumAI. |

## 4. Passage de relais au 2e HumAI

![Passage de relais](schemas/4_passage_de_relais.svg)

```mermaid
sequenceDiagram
    actor C as Client
    actor A as HumAI A (référent)
    participant P as Plateforme (backend)
    participant D as Module dossier (3b)
    actor B as HumAI B

    C->>P: accepte qu'un autre HumAI reprenne son dossier
    A->>P: indisponible / besoin d'une autre expertise
    P->>D: ajouter_intervenant(B, rôle « reprise »)
    D-->>P: refusé si pas de consentement du client
    B->>P: ouvre le dossier
    P->>D: vue_reprise(dossier, B)
    D->>D: vérifie les droits de B, filtre chaque élément
    D->>D: journalise l'accès
    D-->>B: résumé, CR publiés, questions ouvertes,<br/>points en suspens, pièces, chronologie
    B->>C: continue l'échange sans faire répéter le client
```

### Ce que chaque HumAI voit

| | Référent | Reprise | Ponctuel |
|---|---|---|---|
| Branches et questions | toutes | toutes | seulement ses branches |
| CR publiés (dernière version + lien vers les anciennes) | oui | oui | ceux de ses branches |
| CR brouillon / en correction / validé non publié | oui | non (sauf les siens) | non (sauf les siens) |
| Transcripts | oui | sur option | sur option, ses branches |
| Pièces « dossier » | oui | oui | celles de ses branches |
| Pièces « restreintes » | si partagées avec lui | si partagées avec lui | si partagées avec lui |
| Nécessite le consentement du client | non | oui | oui |

La vue indique aussi **combien** d'éléments sont masqués (sans leur contenu), pour
que le HumAI sache qu'il peut demander un accès au référent.

## 5. Exemple : le dossier fictif après le scénario de démonstration

Généré automatiquement depuis la base (`GET /dossiers/{id}/schema`) à la fin de
`python -m dossier.demo data/dossier_fictif.json` :

![Dossier fictif](schemas/5_exemple_dossier_fictif.svg)

```mermaid
flowchart TB
  subgraph B1["Branche : Trésorerie"]
    Q1["Q1 · Ma trésorerie est à découvert chaque fin de…"]
    Q2["Q2 · Mon fournisseur de café vert peut-il m'accor…"]
  end
  subgraph B2["Branche : Recrutement"]
    Q3["Q3 · Je voudrais embaucher un vendeur pour le mar…"]
  end
  Q4{{"Q4 · à rattacher : Puis-je renégocier le prêt de mon torré…"}}
  E1(["Échange 1 · Hélène Garnier"])
  Q1 --> E1
  E2(["Échange 2 · Hélène Garnier"])
  Q2 --> E2
  CR101[/"CR 101 v1 · publie"/]
  E1 --> CR101
  CR102[/"CR 102 v2 · publie"/]
  E1 --> CR102
  CR101 -. corrigé par .-> CR102
  CR103[/"CR 103 v1 · publie"/]
  E2 --> CR103
  CR104[/"CR 104 v1 · brouillon"/]
  E2 --> CR104
  Q1 -->|suite| Q2
  Q2 -.->|suite ?| Q4
```

La vue de reprise correspondante pour le 2e HumAI est dans
[`exemples/reprise_haddad.md`](exemples/reprise_haddad.md), et celle d'une juriste
consultée seulement sur le recrutement dans [`exemples/reprise_lefevre.md`](exemples/reprise_lefevre.md).
