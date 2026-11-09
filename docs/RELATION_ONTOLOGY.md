# Relation ontology

| Type | Direction | Publication gate |
|---|---|---|
| PLAYED_FOR | Player → Club | accepted structured/strong rule |
| MANAGED_CLUB | Coach → Club | head/interim manager only |
| LOANED_TO | Player → Club | explicit loan cue |
| TRANSFERRED_TO | Player → Club | completed move; rumours rejected |
| TEAMMATE_OF | ordered Player pair | confirmed same senior roster season |
| COACHED_PLAYER | Coach → Player | manager spell overlaps confirmed roster |
| ASSISTANT_TO | Coach → Coach | explicit assistant role; passive direction handled |
| TACTICALLY_INFLUENCED_BY | Coach → Coach | manual review required |
| BROKERED_TRANSFER | Agent → Player | destination/event + manual review |
| CONFLICTED_WITH | Person → Person | explicit football event + manual review |

No type permits self-loops. Co-mention, same club in different periods, sentiment, rumour or
assistant status alone never implies another relation.

