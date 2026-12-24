# Data Cleaning Report

| Field | Value |
|---|---|
| Raw rows | 185 |
| Source sha256 | c837693c7eb55627c6b276bdef9ec067dae492e3d49731292a332a7b933b672d |
| Fixed (accepted) | 157 |
| Rejected | 2 |
| Undecided (quarantined) | 26 |
| Accounting check | 185 == 185 |

## Fixed changes

| Row | Tenant | Order | Change |
|---|---|---|---|
| 1 | aurora | ORD-1000 | order_date_normalized |
| 2 | aurora | ORD-1001 | phone_normalized |
| 2 | aurora | ORD-1001 | order_date_normalized |
| 3 | aurora | ORD-1002 | phone_normalized |
| 3 | aurora | ORD-1002 | order_date_normalized |
| 4 | aurora | ORD-1003 | order_date_normalized |
| 5 | aurora | ORD-1004 | phone_normalized |
| 5 | aurora | ORD-1004 | order_date_normalized |
| 7 | aurora | ORD-1006 | phone_normalized |
| 7 | aurora | ORD-1006 | order_date_normalized |
| 8 | aurora | ORD-1007 | phone_normalized |
| 8 | aurora | ORD-1007 | order_date_normalized |
| 9 | aurora | ORD-1008 | phone_normalized |
| 12 | aurora | ORD-1011 | phone_normalized |
| 12 | aurora | ORD-1011 | order_date_normalized |
| 16 | aurora | ORD-1015 | phone_normalized |
| 16 | aurora | ORD-1015 | order_date_normalized |
| 17 | aurora | ORD-1016 | phone_normalized |
| 17 | aurora | ORD-1016 | order_date_normalized |
| 18 | aurora | ORD-1017 | phone_normalized |
| 18 | aurora | ORD-1017 | order_date_normalized |
| 21 | aurora | ORD-1020 | phone_normalized |
| 22 | aurora | ORD-1021 | phone_normalized |
| 22 | aurora | ORD-1021 | order_date_normalized |
| 23 | aurora | ORD-1022 | order_date_normalized |
| 25 | aurora | ORD-1024 | phone_normalized |
| 25 | aurora | ORD-1024 | order_date_normalized |
| 26 | aurora | ORD-1025 | phone_normalized |
| 26 | aurora | ORD-1025 | order_date_normalized |
| 27 | aurora | ORD-1026 | order_date_normalized |
| 28 | aurora | ORD-1027 | phone_normalized |
| 29 | aurora | ORD-1028 | phone_normalized |
| 29 | aurora | ORD-1028 | order_date_normalized |
| 31 | aurora | ORD-1030 | phone_normalized |
| 31 | aurora | ORD-1030 | order_date_normalized |
| 32 | aurora | ORD-1031 | order_date_normalized |
| 36 | aurora | ORD-1035 | phone_normalized |
| 36 | aurora | ORD-1035 | order_date_normalized |
| 37 | aurora | ORD-1036 | order_date_normalized |
| 38 | aurora | ORD-1037 | phone_normalized |
| 38 | aurora | ORD-1037 | order_date_normalized |
| 39 | aurora | ORD-1038 | phone_normalized |
| 40 | aurora | ORD-1039 | order_date_normalized |
| 42 | aurora | ORD-1041 | phone_normalized |
| 42 | aurora | ORD-1041 | order_date_normalized |
| 43 | aurora | ORD-1042 | phone_normalized |
| 43 | aurora | ORD-1042 | order_date_normalized |
| 44 | aurora | ORD-1043 | phone_normalized |
| 45 | aurora | ORD-1044 | order_date_normalized |
| 48 | aurora | ORD-1047 | phone_normalized |
| 48 | aurora | ORD-1047 | order_date_normalized |
| 50 | aurora | ORD-1049 | phone_normalized |
| 51 | aurora | ORD-1050 | phone_normalized |
| 52 | aurora | ORD-1051 | phone_normalized |
| 52 | aurora | ORD-1051 | order_date_normalized |
| 53 | aurora | ORD-1052 | phone_normalized |
| 53 | aurora | ORD-1052 | order_date_normalized |
| 54 | aurora | ORD-1053 | phone_normalized |
| 55 | aurora | ORD-1054 | phone_normalized |
| 56 | aurora | ORD-1055 | phone_normalized |
| 56 | aurora | ORD-1055 | order_date_normalized |
| 58 | aurora | ORD-1057 | order_date_normalized |
| 59 | aurora | ORD-1058 | phone_normalized |
| 60 | aurora | ORD-1059 | phone_normalized |
| 60 | aurora | ORD-1059 | order_date_normalized |
| 62 | bytekart | ORD-1001 | phone_normalized |
| 62 | bytekart | ORD-1001 | order_date_normalized |
| 63 | bytekart | ORD-1002 | phone_normalized |
| 63 | bytekart | ORD-1002 | order_date_normalized |
| 64 | bytekart | ORD-1003 | phone_normalized |
| 64 | bytekart | ORD-1003 | order_date_normalized |
| 66 | bytekart | ORD-1005 | phone_normalized |
| 67 | bytekart | ORD-1006 | order_date_normalized |
| 68 | bytekart | ORD-1007 | phone_normalized |
| 69 | bytekart | ORD-1008 | phone_normalized |
| 69 | bytekart | ORD-1008 | order_date_normalized |
| 70 | bytekart | ORD-1009 | phone_normalized |
| 72 | bytekart | ORD-1011 | phone_normalized |
| 72 | bytekart | ORD-1011 | order_date_normalized |
| 74 | bytekart | ORD-1013 | order_date_normalized |
| 78 | bytekart | ORD-1017 | phone_normalized |
| 78 | bytekart | ORD-1017 | order_date_normalized |
| 79 | bytekart | ORD-1018 | phone_normalized |
| 79 | bytekart | ORD-1018 | order_date_normalized |
| 80 | bytekart | ORD-1019 | phone_normalized |
| 83 | bytekart | ORD-1022 | phone_normalized |
| 83 | bytekart | ORD-1022 | order_date_normalized |
| 84 | bytekart | ORD-1023 | order_date_normalized |
| 85 | bytekart | ORD-1024 | order_date_normalized |
| 86 | bytekart | ORD-1025 | phone_normalized |
| 86 | bytekart | ORD-1025 | order_date_normalized |
| 87 | bytekart | ORD-1026 | phone_normalized |
| 88 | bytekart | ORD-1027 | order_date_normalized |
| 89 | bytekart | ORD-1028 | phone_normalized |
| 89 | bytekart | ORD-1028 | order_date_normalized |
| 90 | bytekart | ORD-1029 | order_date_normalized |
| 91 | bytekart | ORD-1030 | phone_normalized |
| 92 | bytekart | ORD-1031 | phone_normalized |
| 92 | bytekart | ORD-1031 | order_date_normalized |
| 94 | bytekart | ORD-1033 | phone_normalized |
| 94 | bytekart | ORD-1033 | order_date_normalized |
| 96 | bytekart | ORD-1035 | phone_normalized |
| 96 | bytekart | ORD-1035 | order_date_normalized |
| 98 | bytekart | ORD-1037 | phone_normalized |
| 99 | bytekart | ORD-1038 | phone_normalized |
| 100 | bytekart | ORD-1039 | phone_normalized |
| 100 | bytekart | ORD-1039 | order_date_normalized |
| 101 | bytekart | ORD-1040 | phone_normalized |
| 101 | bytekart | ORD-1040 | order_date_normalized |
| 102 | bytekart | ORD-1041 | phone_normalized |
| 103 | bytekart | ORD-1042 | phone_normalized |
| 104 | bytekart | ORD-1043 | phone_normalized |
| 105 | bytekart | ORD-1044 | order_date_normalized |
| 106 | bytekart | ORD-1045 | order_date_normalized |
| 107 | bytekart | ORD-1046 | phone_normalized |
| 107 | bytekart | ORD-1046 | order_date_normalized |
| 109 | bytekart | ORD-1048 | phone_normalized |
| 109 | bytekart | ORD-1048 | order_date_normalized |
| 111 | bytekart | ORD-1050 | phone_normalized |
| 111 | bytekart | ORD-1050 | order_date_normalized |
| 112 | bytekart | ORD-1051 | phone_normalized |
| 112 | bytekart | ORD-1051 | order_date_normalized |
| 113 | bytekart | ORD-1052 | phone_normalized |
| 114 | bytekart | ORD-1053 | phone_normalized |
| 114 | bytekart | ORD-1053 | order_date_normalized |
| 116 | bytekart | ORD-1055 | phone_normalized |
| 116 | bytekart | ORD-1055 | order_date_normalized |
| 117 | bytekart | ORD-1056 | phone_normalized |
| 118 | bytekart | ORD-1057 | phone_normalized |
| 119 | bytekart | ORD-1058 | phone_normalized |
| 119 | bytekart | ORD-1058 | order_date_normalized |
| 120 | bytekart | ORD-1059 | phone_normalized |
| 120 | bytekart | ORD-1059 | order_date_normalized |
| 122 | greenleaf | ORD-1001 | phone_normalized |
| 123 | greenleaf | ORD-1002 | phone_normalized |
| 125 | greenleaf | ORD-1004 | phone_normalized |
| 126 | greenleaf | ORD-1005 | phone_normalized |
| 126 | greenleaf | ORD-1005 | order_date_normalized |
| 127 | greenleaf | ORD-1006 | order_date_normalized |
| 128 | greenleaf | ORD-1007 | phone_normalized |
| 130 | greenleaf | ORD-1009 | order_date_normalized |
| 132 | greenleaf | ORD-1011 | phone_normalized |
| 133 | greenleaf | ORD-1012 | phone_normalized |
| 133 | greenleaf | ORD-1012 | order_date_normalized |
| 134 | greenleaf | ORD-1013 | phone_normalized |
| 134 | greenleaf | ORD-1013 | order_date_normalized |
| 135 | greenleaf | ORD-1014 | order_date_normalized |
| 138 | greenleaf | ORD-1017 | phone_normalized |
| 138 | greenleaf | ORD-1017 | order_date_normalized |
| 139 | greenleaf | ORD-1018 | phone_normalized |
| 140 | greenleaf | ORD-1019 | phone_normalized |
| 141 | greenleaf | ORD-1020 | phone_normalized |
| 142 | greenleaf | ORD-1021 | phone_normalized |
| 142 | greenleaf | ORD-1021 | order_date_normalized |
| 143 | greenleaf | ORD-1022 | phone_normalized |
| 143 | greenleaf | ORD-1022 | order_date_normalized |
| 144 | greenleaf | ORD-1023 | phone_normalized |
| 145 | greenleaf | ORD-1024 | order_date_normalized |
| 146 | greenleaf | ORD-1025 | phone_normalized |
| 147 | greenleaf | ORD-1026 | phone_normalized |
| 147 | greenleaf | ORD-1026 | order_date_normalized |
| 149 | greenleaf | ORD-1028 | phone_normalized |
| 150 | greenleaf | ORD-1029 | phone_normalized |
| 152 | greenleaf | ORD-1031 | phone_normalized |
| 152 | greenleaf | ORD-1031 | order_date_normalized |
| 153 | greenleaf | ORD-1032 | order_date_normalized |
| 154 | greenleaf | ORD-1033 | phone_normalized |
| 154 | greenleaf | ORD-1033 | order_date_normalized |
| 155 | greenleaf | ORD-1034 | phone_normalized |
| 156 | greenleaf | ORD-1035 | phone_normalized |
| 156 | greenleaf | ORD-1035 | order_date_normalized |
| 157 | greenleaf | ORD-1036 | phone_normalized |
| 157 | greenleaf | ORD-1036 | order_date_normalized |
| 159 | greenleaf | ORD-1038 | order_date_normalized |
| 160 | greenleaf | ORD-1039 | phone_normalized |
| 160 | greenleaf | ORD-1039 | order_date_normalized |
| 164 | greenleaf | ORD-1043 | phone_normalized |
| 164 | greenleaf | ORD-1043 | order_date_normalized |
| 166 | greenleaf | ORD-1045 | phone_normalized |
| 167 | greenleaf | ORD-1046 | phone_normalized |
| 167 | greenleaf | ORD-1046 | order_date_normalized |
| 168 | greenleaf | ORD-1047 | phone_normalized |
| 168 | greenleaf | ORD-1047 | order_date_normalized |
| 169 | greenleaf | ORD-1048 | phone_normalized |
| 170 | greenleaf | ORD-1049 | phone_normalized |
| 171 | greenleaf | ORD-1050 | phone_normalized |
| 171 | greenleaf | ORD-1050 | order_date_normalized |
| 172 | greenleaf | ORD-1051 | phone_normalized |
| 172 | greenleaf | ORD-1051 | order_date_normalized |
| 174 | greenleaf | ORD-1053 | phone_normalized |
| 175 | greenleaf | ORD-1054 | phone_normalized |
| 175 | greenleaf | ORD-1054 | order_date_normalized |
| 177 | greenleaf | ORD-1056 | phone_normalized |
| 178 | greenleaf | ORD-1057 | phone_normalized |
| 178 | greenleaf | ORD-1057 | order_date_normalized |
| 179 | greenleaf | ORD-1058 | phone_normalized |
| 179 | greenleaf | ORD-1058 | order_date_normalized |
| 180 | greenleaf | ORD-1059 | order_date_normalized |
| 181 | aurora | ORD-1010 | missing_status_loaded_as_unknown |
| 181 | aurora | ORD-1010 | duplicate_row_deduplicated |
| 182 | aurora | ORD-2001 | phone_normalized |
| 183 | aurora | ORD-2002 | order_date_normalized |
| 184 | bytekart | ORD-2001 | phone_normalized |
| 184 | bytekart | ORD-2001 | order_date_normalized |
| 185 | greenleaf | ORD-2003 | phone_normalized |

## Rejected rows

| Row | Tenant | Order | Reason | Recorded changes |
|---|---|---|---|---|
| 6 | aurora | ORD-1005 | negative_total | phone_normalized |
| 71 | bytekart | ORD-1010 | impossible_date | phone_normalized |

## Quarantined rows (undecided, fail closed)

| Row | Tenant | Order | Reason | Stored | Recorded changes |
|---|---|---|---|---|---|
| 11 | aurora | ORD-1010 | missing_status | yes | missing_status_loaded_as_unknown |
| 13 | aurora | ORD-1012 | missing_status | yes | phone_normalized, order_date_normalized, missing_status_loaded_as_unknown |
| 24 | aurora | ORD-1023 | missing_status | yes | phone_normalized, order_date_normalized, missing_status_loaded_as_unknown |
| 33 | aurora | ORD-1032 | missing_status | yes | phone_normalized, missing_status_loaded_as_unknown |
| 35 | aurora | ORD-1034 | missing_status | yes | phone_normalized, order_date_normalized, missing_status_loaded_as_unknown |
| 46 | aurora | ORD-1045 | missing_status | yes | order_date_normalized, missing_status_loaded_as_unknown |
| 47 | aurora | ORD-1046 | missing_status | yes | missing_status_loaded_as_unknown |
| 49 | aurora | ORD-1048 | missing_status | yes | phone_normalized, missing_status_loaded_as_unknown |
| 57 | aurora | ORD-1056 | missing_status | yes | phone_normalized, missing_status_loaded_as_unknown |
| 75 | bytekart | ORD-1014 | missing_status | yes | phone_normalized, missing_status_loaded_as_unknown |
| 76 | bytekart | ORD-1015 | missing_status | yes | phone_normalized, order_date_normalized, missing_status_loaded_as_unknown |
| 81 | bytekart | ORD-1020 | missing_status | yes | missing_status_loaded_as_unknown |
| 82 | bytekart | ORD-1021 | missing_status | yes | phone_normalized, order_date_normalized, missing_status_loaded_as_unknown |
| 93 | bytekart | ORD-1032 | missing_status | yes | phone_normalized, order_date_normalized, missing_status_loaded_as_unknown |
| 95 | bytekart | ORD-1034 | missing_status | yes | phone_normalized, order_date_normalized, missing_status_loaded_as_unknown |
| 97 | bytekart | ORD-1036 | missing_status | yes | phone_normalized, order_date_normalized, missing_status_loaded_as_unknown |
| 108 | bytekart | ORD-1047 | missing_status | yes | phone_normalized, order_date_normalized, missing_status_loaded_as_unknown |
| 110 | bytekart | ORD-1049 | missing_status | yes | phone_normalized, order_date_normalized, missing_status_loaded_as_unknown |
| 129 | greenleaf | ORD-1008 | missing_status | yes | phone_normalized, order_date_normalized, missing_status_loaded_as_unknown |
| 136 | greenleaf | ORD-1015 | missing_status | yes | phone_normalized, order_date_normalized, missing_status_loaded_as_unknown |
| 137 | greenleaf | ORD-1016 | missing_status | yes | missing_status_loaded_as_unknown |
| 151 | greenleaf | ORD-1030 | missing_status | yes | phone_normalized, missing_status_loaded_as_unknown |
| 161 | greenleaf | ORD-1040 | missing_status | yes | phone_normalized, missing_status_loaded_as_unknown |
| 163 | greenleaf | ORD-1042 | missing_status | yes | phone_normalized, order_date_normalized, missing_status_loaded_as_unknown |
| 165 | greenleaf | ORD-1044 | missing_status | yes | phone_normalized, order_date_normalized, missing_status_loaded_as_unknown |
| 173 | greenleaf | ORD-1052 | missing_status | yes | phone_normalized, missing_status_loaded_as_unknown |
