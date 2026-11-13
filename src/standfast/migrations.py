"""Schema migrations: append-only, contiguity-checked by the store.

Split from :mod:`standfast.store` at the schema-history seam: this
module is the record of how the database shape evolved, store.py is
the runtime that applies it. Never edit a shipped migration; add the
next number. A database from a newer Standfast is refused rather than
guessed at.
"""

from __future__ import annotations

from standfast.schema_early import EARLY_MIGRATIONS
from standfast.schema_v7 import MIGRATION_7
from standfast.schema_v8 import MIGRATION_8
from standfast.schema_v9 import MIGRATION_9
from standfast.schema_v10 import MIGRATION_10
from standfast.schema_v11 import MIGRATION_11
from standfast.schema_v12 import MIGRATION_12
from standfast.schema_v13 import MIGRATION_13
from standfast.schema_v14 import MIGRATION_14
from standfast.schema_v15 import MIGRATION_15
from standfast.schema_v16 import MIGRATION_16
from standfast.schema_v17 import MIGRATION_17
from standfast.schema_v18 import MIGRATION_18
from standfast.schema_v19 import MIGRATION_19
from standfast.schema_v20 import MIGRATION_20
from standfast.schema_v21 import MIGRATION_21
from standfast.schema_v22 import MIGRATION_22
from standfast.schema_v23 import MIGRATION_23
from standfast.schema_v24 import MIGRATION_24
from standfast.schema_v25 import MIGRATION_25
from standfast.schema_v26 import MIGRATION_26
from standfast.schema_v27 import MIGRATION_27
from standfast.schema_v28 import MIGRATION_28
from standfast.schema_v29 import MIGRATION_29
from standfast.schema_v30 import MIGRATION_30
from standfast.schema_v31 import MIGRATION_31
from standfast.schema_v32 import MIGRATION_32
from standfast.schema_v33 import MIGRATION_33
from standfast.schema_v34 import MIGRATION_34
from standfast.schema_v35 import MIGRATION_35
from standfast.schema_v36 import MIGRATION_36
from standfast.schema_v37 import MIGRATION_37
from standfast.schema_v38 import MIGRATION_38
from standfast.schema_v39 import MIGRATION_39
from standfast.schema_v40 import MIGRATION_40
from standfast.schema_v41 import MIGRATION_41
from standfast.schema_v42 import MIGRATION_42
from standfast.schema_v43 import MIGRATION_43
from standfast.schema_v44 import MIGRATION_44
from standfast.schema_v45 import MIGRATION_45
from standfast.schema_v46 import MIGRATION_46
from standfast.schema_v47 import MIGRATION_47
from standfast.schema_v48 import MIGRATION_48
from standfast.schema_v49 import MIGRATION_49
from standfast.schema_v50 import MIGRATION_50
from standfast.schema_v51 import MIGRATION_51
from standfast.schema_v52 import MIGRATION_52
from standfast.schema_v53 import MIGRATION_53
from standfast.schema_v54 import MIGRATION_54
from standfast.schema_v55 import MIGRATION_55
from standfast.schema_v56 import MIGRATION_56
from standfast.schema_v57 import MIGRATION_57
from standfast.schema_v58 import MIGRATION_58
from standfast.schema_v59 import MIGRATION_59
from standfast.schema_v60 import MIGRATION_60
from standfast.schema_v61 import MIGRATION_61
from standfast.schema_v62 import MIGRATION_62
from standfast.schema_v63 import MIGRATION_63
from standfast.schema_v64 import MIGRATION_64
from standfast.schema_v65 import MIGRATION_65
from standfast.schema_v66 import MIGRATION_66
from standfast.schema_v67 import MIGRATION_67
from standfast.schema_v68 import MIGRATION_68
from standfast.schema_v69 import MIGRATION_69
from standfast.schema_v70 import MIGRATION_70
from standfast.schema_v71 import MIGRATION_71
from standfast.schema_v72 import MIGRATION_72

# Append-only. Never edit a shipped migration; add the next number.
# Migrations 1-6 live in schema_early, 7-72 in schema_v7..schema_v72,
# so this file stays the readable index.
MIGRATIONS: tuple[tuple[int, str], ...] = (
    *EARLY_MIGRATIONS,
    (7, MIGRATION_7),
    (8, MIGRATION_8),
    (9, MIGRATION_9),
    (10, MIGRATION_10),
    (11, MIGRATION_11),
    (12, MIGRATION_12),
    (13, MIGRATION_13),
    (14, MIGRATION_14),
    (15, MIGRATION_15),
    (16, MIGRATION_16),
    (17, MIGRATION_17),
    (18, MIGRATION_18),
    (19, MIGRATION_19),
    (20, MIGRATION_20),
    (21, MIGRATION_21),
    (22, MIGRATION_22),
    (23, MIGRATION_23),
    (24, MIGRATION_24),
    (25, MIGRATION_25),
    (26, MIGRATION_26),
    (27, MIGRATION_27),
    (28, MIGRATION_28),
    (29, MIGRATION_29),
    (30, MIGRATION_30),
    (31, MIGRATION_31),
    (32, MIGRATION_32),
    (33, MIGRATION_33),
    (34, MIGRATION_34),
    (35, MIGRATION_35),
    (36, MIGRATION_36),
    (37, MIGRATION_37),
    (38, MIGRATION_38),
    (39, MIGRATION_39),
    (40, MIGRATION_40),
    (41, MIGRATION_41),
    (42, MIGRATION_42),
    (43, MIGRATION_43),
    (44, MIGRATION_44),
    (45, MIGRATION_45),
    (46, MIGRATION_46),
    (47, MIGRATION_47),
    (48, MIGRATION_48),
    (49, MIGRATION_49),
    (50, MIGRATION_50),
    (51, MIGRATION_51),
    (52, MIGRATION_52),
    (53, MIGRATION_53),
    (54, MIGRATION_54),
    (55, MIGRATION_55),
    (56, MIGRATION_56),
    (57, MIGRATION_57),
    (58, MIGRATION_58),
    (59, MIGRATION_59),
    (60, MIGRATION_60),
    (61, MIGRATION_61),
    (62, MIGRATION_62),
    (63, MIGRATION_63),
    (64, MIGRATION_64),
    (65, MIGRATION_65),
    (66, MIGRATION_66),
    (67, MIGRATION_67),
    (68, MIGRATION_68),
    (69, MIGRATION_69),
    (70, MIGRATION_70),
    (71, MIGRATION_71),
    (72, MIGRATION_72),
)
