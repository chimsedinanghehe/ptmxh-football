# Graph algorithms

- `social_people` is an undirected projection of `TEAMMATE_OF`, `COACHED_PLAYER` and
  `ASSISTANT_TO` for degree, betweenness, Louvain and shortest path.
- `coach_influence` is directed and contains `ASSISTANT_TO` and
  `TACTICALLY_INFLUENCED_BY`.
- `club_movement` keeps Player/Coach→Club edges separate.

NetworkX is the required fallback. Link prediction functions return candidate pairs only and
never production facts. Temporal evaluation must build the train graph before the cutoff and
avoid future rosters/edges; otherwise label the experiment as random-split with limitations.

