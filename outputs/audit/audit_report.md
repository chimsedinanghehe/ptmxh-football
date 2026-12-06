# Football KG Semantic Audit Report (2fa6c9e36b8c5147)

- **Audited edges**: 27992 / 27992
- **Provider / Model**: `openai` / `gpt-4o-mini`
- **Correct**: 18973 (67.78%)
- **Incorrect**: 1451 (5.18%)
- **Uncertain**: 7568 (27.04%)
- **Estimated Cost (USD)**: 2.904775

## 1. Error Categories (Incorrect Edges)
| Category | Count |
| :--- | ---: |
| `temporal_mismatch` | 573 |
| `false_positive_context` | 323 |
| `wrong_entity` | 308 |
| `role_mismatch` | 246 |
| `insufficient_evidence` | 1 |

## 2. Breakdown by Relation Type
| Relation | Total | Correct | Incorrect | Uncertain | Error % |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `PLAYED_FOR` | 9567 | 6980 | 392 | 2195 | 4.10% |
| `TEAMMATE_OF` | 6628 | 3027 | 521 | 3080 | 7.86% |
| `LOANED_TO` | 4335 | 3144 | 209 | 982 | 4.82% |
| `MANAGED_CLUB` | 3757 | 2688 | 70 | 999 | 1.86% |
| `TRANSFERRED_TO` | 2451 | 2100 | 231 | 120 | 9.42% |
| `COACHED_PLAYER` | 885 | 700 | 19 | 166 | 2.15% |
| `ASSISTANT_TO` | 125 | 119 | 3 | 3 | 2.40% |
| `CONFLICTED_WITH` | 102 | 96 | 3 | 3 | 2.94% |
| `TACTICALLY_INFLUENCED_BY` | 99 | 88 | 1 | 10 | 1.01% |
| `REPRESENTED_BY` | 25 | 15 | 1 | 9 | 4.00% |
| `BROKERED_TRANSFER` | 15 | 15 | 0 | 0 | 0.00% |
| `LEFT_CLUB_DUE_TO_CONFLICT` | 3 | 1 | 1 | 1 | 33.33% |

## 3. Breakdown by Extraction Method
| Method | Total | Correct | Incorrect | Uncertain | Error % |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `infobox` | 12790 | 9569 | 104 | 3117 | 0.81% |
| `temporal_inference` | 7513 | 3727 | 540 | 3246 | 7.19% |
| `spacy_matcher` | 5932 | 4612 | 639 | 681 | 10.77% |
| `club_page` | 1724 | 1042 | 168 | 514 | 9.74% |
| `dependency_rule` | 17 | 15 | 0 | 2 | 0.00% |
| `wikipedia_anchor` | 16 | 8 | 0 | 8 | 0.00% |

## 4. Rule Impact (by rule_id)
| Rule ID | Total | Incorrect | Uncertain | Error % |
| :--- | ---: | ---: | ---: | ---: |
| `confirmed_senior_roster_overlap_v1` | 6628 | 521 | 3080 | 7.86% |
| `played_for_v1` | 929 | 208 | 310 | 22.39% |
| `club_current_player_v1` | 1585 | 157 | 485 | 9.91% |
| `joined_on_loan_v1` | 1290 | 133 | 60 | 10.31% |
| `signed_for_v1` | 1248 | 115 | 61 | 9.21% |
| `joined_club_v1` | 1181 | 114 | 59 | 9.65% |
| `infobox_senior_career_v1` | 9747 | 81 | 2307 | 0.83% |
| `loaned_to_v1` | 447 | 27 | 19 | 6.04% |
| `infobox_managerial_career_v1` | 3043 | 23 | 810 | 0.76% |
| `managed_club_v1` | 261 | 22 | 113 | 8.43% |
| `completed_move_v1` | 258 | 22 | 4 | 8.53% |
| `manager_roster_overlap_v1` | 885 | 19 | 166 | 2.15% |
| `appointed_manager_v1` | 319 | 13 | 45 | 4.08% |
| `club_current_coach_v1` | 179 | 13 | 33 | 7.26% |
| `announced_signing_v1` | 107 | 7 | 11 | 6.54% |
| `assistant_to_active_v2` | 81 | 3 | 1 | 3.70% |
| `tactically_influenced_v2` | 51 | 1 | 3 | 1.96% |
| `public_dispute_v2` | 31 | 1 | 0 | 3.23% |
| `possessive_agent_v1` | 8 | 1 | 1 | 12.50% |
| `confrontation_with_v1` | 8 | 1 | 1 | 12.50% |
| `appearances_for_v1` | 5 | 1 | 2 | 20.00% |
| `left_after_falling_out_v1` | 3 | 1 | 1 | 33.33% |
| `personal_rivalry_v1` | 1 | 1 | 0 | 100.00% |
| `tunnel_bust_up_v1` | 1 | 1 | 0 | 100.00% |
| `assistant_as_possessive_v1` | 31 | 0 | 2 | 0.00% |
| `clashed_with_v1` | 28 | 0 | 1 | 0.00% |
| `page_source_targets_after_list_v1` | 18 | 0 | 4 | 0.00% |
| `explicit_agent_link_v1` | 16 | 0 | 8 | 0.00% |
| `assistant_under_manager_v1` | 16 | 0 | 0 | 0.00% |
| `sources_after_page_target_v1` | 14 | 0 | 2 | 0.00% |
| `cited_coaching_influence_v1` | 12 | 0 | 0 | 0.00% |
| `direct_dispute_v1` | 11 | 0 | 0 | 0.00% |
| `violent_incident_v1` | 10 | 0 | 0 | 0.00% |
| `tactical_inspiration_v1` | 10 | 0 | 1 | 0.00% |
| `negotiated_transfer_v1` | 9 | 0 | 0 | 0.00% |
| `agent_subject_represents_v1` | 6 | 0 | 1 | 0.00% |
| `assistant_of_manager_v1` | 6 | 0 | 0 | 0.00% |
| `altercation_with_v1` | 6 | 0 | 0 | 0.00% |
| `agent_clients_v1` | 6 | 0 | 0 | 0.00% |
| `sources_before_page_target_v1` | 4 | 0 | 0 | 0.00% |
| `brokered_move_v1` | 4 | 0 | 0 | 0.00% |
| `professional_rift_v1` | 3 | 0 | 0 | 0.00% |
| `public_exchange_v1` | 3 | 0 | 0 | 0.00% |
| `tactical_principles_v2` | 2 | 0 | 0 | 0.00% |
| `tactical_mentor_v1` | 2 | 0 | 0 | 0.00% |
| `oversaw_transfer_v1` | 1 | 0 | 0 | 0.00% |
| `page_subject_physical_assault_v1` | 1 | 0 | 0 | 0.00% |
| `falling_out_hyphen_v1` | 1 | 0 | 0 | 0.00% |
| `represented_by_agent_v1` | 1 | 0 | 0 | 0.00% |
| `page_source_target_before_v1` | 1 | 0 | 0 | 0.00% |
| `coordinated_fell_out_v2` | 1 | 0 | 1 | 0.00% |
| `arranged_move_v1` | 1 | 0 | 0 | 0.00% |
| `argument_with_v1` | 1 | 0 | 0 | 0.00% |
| `page_target_source_before_v1` | 1 | 0 | 0 | 0.00% |
| `coordinated_dispute_v2` | 1 | 0 | 0 | 0.00% |
| `assistant_to_passive_v1` | 1 | 0 | 0 | 0.00% |
| `dispute_between_people_v2` | 1 | 0 | 0 | 0.00% |
| `page_subject_self_between_v1` | 1 | 0 | 0 | 0.00% |
| `eye_poking_v1` | 1 | 0 | 0 | 0.00% |
| `studied_training_methods_v1` | 1 | 0 | 0 | 0.00% |
| `assistant_becoming_possessive_v1` | 1 | 0 | 0 | 0.00% |
| `violent_pronoun_target_v2` | 1 | 0 | 0 | 0.00% |

## 5. Sample Incorrect Edges (Top 15)
- `TRANSFERRED_TO` **Jack Wilshere -> Borussia Dortmund** (`spacy_matcher`, rules=`joined_club_v1`, cat=`false_positive_context`): The evidence states that Jack Wilshere departed Arsenal, but it does not support that he transferred to Borussia Dortmund.
- `TEAMMATE_OF` **Jonathan Leko -> Alex Pritchard** (`temporal_inference`, rules=`confirmed_senior_roster_overlap_v1`, cat=`temporal_mismatch`): Jonathan Leko played for West Bromwich Albion from 2015 to 2020, while Alex Pritchard was loaned to the club only from 2016 to 2017, which does not support overlapping time.
- `TRANSFERRED_TO` **Sean McGinty -> Torquay United F.C.** (`spacy_matcher`, rules=`joined_club_v1|signed_for_v1`, cat=`false_positive_context`): The evidence states that Sean McGinty signed for Torquay United but does not confirm a transfer to the club.
- `LOANED_TO` **Alex McCarthy -> Tranmere Rovers F.C.** (`spacy_matcher`, rules=`joined_on_loan_v1`, cat=`wrong_entity`): The evidence states McCarthy joined Yeovil on loan, not Tranmere Rovers.
- `TRANSFERRED_TO` **Diego Costa -> S.C. Braga** (`spacy_matcher`, rules=`signed_for_v1`, cat=`wrong_entity`): The evidence states that Costa signed for Braga, but it does not confirm a TRANSFERRED_TO relationship; it is ambiguous.
- `TEAMMATE_OF` **Liam O'Neil (footballer) -> Serge Gnabry** (`temporal_inference`, rules=`confirmed_senior_roster_overlap_v1`, cat=`temporal_mismatch`): Liam O'Neil played for West Bromwich Albion from 2012 to 2015, while Serge Gnabry was loaned to the club from 2015 to 2016, indicating no overlap.
- `PLAYED_FOR` **Patrice Evra -> OGC Nice** (`spacy_matcher`, rules=`played_for_v1`, cat=`role_mismatch`): The evidence indicates that Patrice Evra played for Nice after joining Monza, but does not confirm a direct playing relationship with OGC Nice.
- `PLAYED_FOR` **Robin van Persie -> Nottingham Forest F.C.** (`spacy_matcher`, rules=`played_for_v1`, cat=`wrong_entity`): The evidence does not mention Nottingham Forest F.C. as a club Robin van Persie played for, contradicting the edge.
- `TEAMMATE_OF` **Peter Crouch -> Rahis Nabi** (`temporal_inference`, rules=`confirmed_senior_roster_overlap_v1`, cat=`temporal_mismatch`): The base records show that Peter Crouch played for Burnley F.C. from 2019 to 2020, while Rahis Nabi has no records, indicating they did not overlap.
- `LOANED_TO` **Jermain Defoe -> Tottenham Hotspur F.C.** (`infobox`, rules=`infobox_senior_career_v1`, cat=`role_mismatch`): The evidence indicates that Jermain Defoe was not loaned to Tottenham Hotspur but rather had a permanent transfer; thus, the LOANED_TO relation is incorrect.
- `TRANSFERRED_TO` **Len Shackleton -> Sunderland A.F.C.** (`spacy_matcher`, rules=`signed_for_v1`, cat=`wrong_entity`): The evidence mentions John Shackleton signing for Sunderland, but it does not confirm that Len Shackleton transferred there.
- `TRANSFERRED_TO` **Sam Allardyce -> Charlton Athletic F.C.** (`spacy_matcher`, rules=`joined_club_v1`, cat=`false_positive_context`): The evidence states he came close to joining Charlton but does not confirm a transfer.
- `TRANSFERRED_TO` **John Gregory (footballer) -> Queen's Park F.C.** (`spacy_matcher`, rules=`signed_for_v1`, cat=`wrong_entity`): The evidence states he signed for Queen's Park Rangers, not Queen's Park.
- `PLAYED_FOR` **Dudu Biton -> Maccabi Tel Aviv F.C.** (`spacy_matcher`, rules=`played_for_v1`, cat=`false_positive_context`): The evidence states he played for Maccabi Tel Aviv but does not confirm the specific time frame.
- `PLAYED_FOR` **Dan Gosling -> 2019–20 AFC Bournemouth season** (`club_page`, rules=`club_current_player_v1`, cat=`wrong_entity`): The edge claims Dan Gosling played for AFC Bournemouth, but the evidence refers to the 2019–20 season, which is not a club but a season context.
