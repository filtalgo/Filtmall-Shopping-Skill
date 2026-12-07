from ..phonemetadata import NumberFormat, PhoneNumberDesc, PhoneMetadata



# ---- region_LC.py ----

PHONE_METADATA_LC = PhoneMetadata(id='LC', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='9\\d\\d', possible_length=(3,)),
    toll_free=PhoneNumberDesc(national_number_pattern='9(?:11|88|99)', example_number='911', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='9(?:11|99)', example_number='911', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='9(?:11|88|99)', example_number='911', possible_length=(3,)),
    short_data=True)

# ---- region_LI.py ----

PHONE_METADATA_LI = PhoneMetadata(id='LI', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d{2,3}', possible_length=(3, 4)),
    toll_free=PhoneNumberDesc(national_number_pattern='1(?:1[278]|44)', example_number='112', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='1(?:1[278]|44)', example_number='112', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:1(?:[278]|45)|4[3-57]|50|75|81[18])', example_number='112', possible_length=(3, 4)),
    short_data=True)

# ---- region_LK.py ----

PHONE_METADATA_LK = PhoneMetadata(id='LK', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d{2,3}', possible_length=(3, 4)),
    toll_free=PhoneNumberDesc(national_number_pattern='11[02689]', example_number='110', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='11[02689]', example_number='110', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:1[024-9]|3(?:00|1[2-49]|2[23]|3[1-3]|44|5[07]|[67]9|88|9[039])|9(?:0[0-2589]|1[0-357-9]|2[0-25689]|3[0389]|4[0489]|5[014-69]|6[0-2689]|7[03579]|8[02457-9]|9[0-2569]))', example_number='110', possible_length=(3, 4)),
    short_data=True)

# ---- region_LR.py ----

PHONE_METADATA_LR = PhoneMetadata(id='LR', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[3489]\\d{2,3}', possible_length=(3, 4)),
    toll_free=PhoneNumberDesc(national_number_pattern='355|911', example_number='355', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='355|911', example_number='355', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='355|4040|8(?:400|933)|911', example_number='355', possible_length=(3, 4)),
    carrier_specific=PhoneNumberDesc(national_number_pattern='(?:404|8(?:40|93))\\d', example_number='4040', possible_length=(4,)),
    sms_services=PhoneNumberDesc(national_number_pattern='(?:404|8(?:40|93))\\d', example_number='4040', possible_length=(4,)),
    short_data=True)

# ---- region_LS.py ----

PHONE_METADATA_LS = PhoneMetadata(id='LS', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d\\d', possible_length=(3,)),
    toll_free=PhoneNumberDesc(national_number_pattern='11[257]', example_number='112', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='11[257]', example_number='112', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='11[257]', example_number='112', possible_length=(3,)),
    short_data=True)

# ---- region_LT.py ----

PHONE_METADATA_LT = PhoneMetadata(id='LT', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[01]\\d(?:\\d(?:\\d{3})?)?', possible_length=(2, 3, 6)),
    toll_free=PhoneNumberDesc(national_number_pattern='0(?:11?|22?|33?)|1(?:0[1-3]|1(?:2|6111))|116(?:0\\d|12)\\d', example_number='01', possible_length=(2, 3, 6)),
    emergency=PhoneNumberDesc(national_number_pattern='0(?:11?|22?|33?)|1(?:0[1-3]|12)', example_number='01', possible_length=(2, 3)),
    short_code=PhoneNumberDesc(national_number_pattern='0(?:11?|22?|33?)|1(?:0[1-3]|1(?:[27-9]|6(?:000|1(?:1[17]|23))))', example_number='01', possible_length=(2, 3, 6)),
    short_data=True)

# ---- region_LU.py ----

PHONE_METADATA_LU = PhoneMetadata(id='LU', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d{2,5}', possible_length=(3, 4, 5, 6)),
    toll_free=PhoneNumberDesc(national_number_pattern='11(?:[23]|6\\d{3})', example_number='112', possible_length=(3, 6)),
    emergency=PhoneNumberDesc(national_number_pattern='11[23]', example_number='112', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='11(?:[23]|6(?:000|111))|1(?:18|[25]\\d|3)\\d\\d', example_number='112', possible_length=(3, 4, 5, 6)),
    short_data=True)

# ---- region_LV.py ----

PHONE_METADATA_LV = PhoneMetadata(id='LV', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[018]\\d{1,5}', possible_length=(2, 3, 4, 5, 6)),
    toll_free=PhoneNumberDesc(national_number_pattern='0[1-3]|11(?:[023]|6\\d{3})', example_number='01', possible_length=(2, 3, 6)),
    premium_rate=PhoneNumberDesc(national_number_pattern='1180|821\\d\\d', example_number='1180', possible_length=(4, 5)),
    emergency=PhoneNumberDesc(national_number_pattern='0[1-3]|11[023]', example_number='01', possible_length=(2, 3)),
    short_code=PhoneNumberDesc(national_number_pattern='0[1-4]|1(?:1(?:[02-4]|6(?:000|111)|8[0189])|(?:5|65)5|77)|821[57]4', example_number='01', possible_length=(2, 3, 4, 5, 6)),
    standard_rate=PhoneNumberDesc(national_number_pattern='1181', example_number='1181', possible_length=(4,)),
    carrier_specific=PhoneNumberDesc(national_number_pattern='165\\d', example_number='1650', possible_length=(4,)),
    short_data=True)

# ---- region_LY.py ----

PHONE_METADATA_LY = PhoneMetadata(id='LY', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d\\d', possible_length=(3,)),
    toll_free=PhoneNumberDesc(national_number_pattern='19[013]', example_number='190', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='19[013]', example_number='190', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='19[013]', example_number='190', possible_length=(3,)),
    short_data=True)

# ---- region_MA.py ----

PHONE_METADATA_MA = PhoneMetadata(id='MA', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d\\d?', possible_length=(2, 3)),
    toll_free=PhoneNumberDesc(national_number_pattern='1(?:[59]|77)', example_number='15', possible_length=(2, 3)),
    emergency=PhoneNumberDesc(national_number_pattern='1(?:[59]|77)', example_number='15', possible_length=(2, 3)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:[59]|77)', example_number='15', possible_length=(2, 3)),
    short_data=True)

# ---- region_MC.py ----

PHONE_METADATA_MC = PhoneMetadata(id='MC', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d\\d?', possible_length=(2, 3)),
    toll_free=PhoneNumberDesc(national_number_pattern='1(?:12|[578])', example_number='15', possible_length=(2, 3)),
    emergency=PhoneNumberDesc(national_number_pattern='1(?:12|[578])', example_number='15', possible_length=(2, 3)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:12|41|[578])', example_number='15', possible_length=(2, 3)),
    short_data=True)

# ---- region_MD.py ----

PHONE_METADATA_MD = PhoneMetadata(id='MD', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[19]\\d{2,5}', possible_length=(3, 4, 5, 6)),
    toll_free=PhoneNumberDesc(national_number_pattern='11(?:2|6(?:000|1(?:11|2\\d)))|90[1-3]', example_number='112', possible_length=(3, 6)),
    emergency=PhoneNumberDesc(national_number_pattern='112|90[1-3]', example_number='112', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:1(?:2|6(?:00[06]|1(?:1[17]|23))|8\\d\\d?|99)|90[04-9])|90[1-3]|1(?:4\\d\\d|6[0-389]|9[1-4])\\d', example_number='112', possible_length=(3, 4, 5, 6)),
    short_data=True)

# ---- region_ME.py ----

PHONE_METADATA_ME = PhoneMetadata(id='ME', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d{2,5}', possible_length=(3, 4, 5, 6)),
    toll_free=PhoneNumberDesc(national_number_pattern='1(?:12|2[2-4])', example_number='112', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='1(?:12|2[2-4])', example_number='112', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:1(?:(?:[013-57-9]|6\\d\\d)\\d|2)|[249]\\d{3}|5999|8(?:0[089]|1[0-8]|888))|1(?:[02-5]\\d\\d|60[06]|700)|12\\d', example_number='112', possible_length=(3, 4, 5, 6)),
    short_data=True)

# ---- region_MF.py ----

PHONE_METADATA_MF = PhoneMetadata(id='MF', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[13]\\d(?:\\d\\d(?:\\d{2})?)?', possible_length=(2, 4, 6)),
    toll_free=PhoneNumberDesc(national_number_pattern='1[578]|3(?:00|1[0-689])\\d', example_number='15', possible_length=(2, 4)),
    premium_rate=PhoneNumberDesc(national_number_pattern='3[2469]\\d\\d', example_number='3200', possible_length=(4,)),
    emergency=PhoneNumberDesc(national_number_pattern='1[578]', example_number='15', possible_length=(2,)),
    short_code=PhoneNumberDesc(national_number_pattern='1[578]|3(?:00[0-79]|1[0-689]\\d)|(?:118[02-9]|3[2469])\\d\\d', example_number='15', possible_length=(2, 4, 6)),
    short_data=True)

# ---- region_MG.py ----

PHONE_METADATA_MG = PhoneMetadata(id='MG', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d\\d?', possible_length=(2, 3)),
    toll_free=PhoneNumberDesc(national_number_pattern='1(?:1[78]|[78])', example_number='17', possible_length=(2, 3)),
    emergency=PhoneNumberDesc(national_number_pattern='1(?:1[78]|[78])', example_number='17', possible_length=(2, 3)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:1[78]|[78])', example_number='17', possible_length=(2, 3)),
    short_data=True)

# ---- region_MH.py ----

PHONE_METADATA_MH = PhoneMetadata(id='MH', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='9\\d\\d', possible_length=(3,)),
    toll_free=PhoneNumberDesc(national_number_pattern='911', example_number='911', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='911', example_number='911', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='911', example_number='911', possible_length=(3,)),
    short_data=True)

# ---- region_MK.py ----

PHONE_METADATA_MK = PhoneMetadata(id='MK', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d\\d(?:\\d(?:\\d{2})?)?', possible_length=(3, 4, 6)),
    toll_free=PhoneNumberDesc(national_number_pattern='1(?:1(?:2|6\\d{3})|9[2-4])', example_number='112', possible_length=(3, 6)),
    emergency=PhoneNumberDesc(national_number_pattern='1(?:12|9[2-4])', example_number='112', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:1(?:2|8\\d)|3\\d|9[2-4])|1(?:16|2\\d)\\d{3}', example_number='112', possible_length=(3, 4, 6)),
    short_data=True)

# ---- region_ML.py ----

PHONE_METADATA_ML = PhoneMetadata(id='ML', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[136-8]\\d{1,4}', possible_length=(2, 3, 4, 5)),
    toll_free=PhoneNumberDesc(national_number_pattern='1[578]|(?:352|67)00|7402|(?:677|744|8000)\\d', example_number='15', possible_length=(2, 4, 5)),
    premium_rate=PhoneNumberDesc(national_number_pattern='(?:12|800)2\\d|3(?:52(?:11|2[02]|3[04-6]|99)|7574)', example_number='1220', possible_length=(4, 5)),
    emergency=PhoneNumberDesc(national_number_pattern='1[578]', example_number='15', possible_length=(2,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:1(?:[013-9]\\d|2)|2(?:1[02-469]|2[13])|[578])|350(?:35|57)|67(?:0[09]|[59]9|77|8[89])|74(?:0[02]|44|55)|800[0-2][12]|3(?:52|[67]\\d)\\d\\d', example_number='15', possible_length=(2, 3, 4, 5)),
    standard_rate=PhoneNumberDesc(national_number_pattern='37(?:433|575)|7400|8001\\d', example_number='7400', possible_length=(4, 5)),
    carrier_specific=PhoneNumberDesc(national_number_pattern='3503\\d|(?:3[67]\\d|800)\\d\\d', example_number='35030', possible_length=(5,)),
    sms_services=PhoneNumberDesc(national_number_pattern='374(?:0[24-9]|[1-9]\\d)|7400|3(?:6\\d|75)\\d\\d', example_number='7400', possible_length=(4, 5)),
    short_data=True)

# ---- region_MM.py ----

PHONE_METADATA_MM = PhoneMetadata(id='MM', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d\\d', possible_length=(3,)),
    toll_free=PhoneNumberDesc(national_number_pattern='199', example_number='199', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='199', example_number='199', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='199', example_number='199', possible_length=(3,)),
    short_data=True)

# ---- region_MN.py ----

PHONE_METADATA_MN = PhoneMetadata(id='MN', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d\\d', possible_length=(3,)),
    toll_free=PhoneNumberDesc(national_number_pattern='10[0-35]', example_number='100', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='10[0-35]', example_number='100', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='10[0-35]', example_number='100', possible_length=(3,)),
    short_data=True)

# ---- region_MO.py ----

PHONE_METADATA_MO = PhoneMetadata(id='MO', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='9\\d\\d', possible_length=(3,)),
    toll_free=PhoneNumberDesc(national_number_pattern='999', example_number='999', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='999', example_number='999', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='999', example_number='999', possible_length=(3,)),
    short_data=True)

# ---- region_MP.py ----

PHONE_METADATA_MP = PhoneMetadata(id='MP', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='9\\d\\d', possible_length=(3,)),
    toll_free=PhoneNumberDesc(national_number_pattern='9(?:11|88)', example_number='911', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='911', example_number='911', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='9(?:11|88)', example_number='911', possible_length=(3,)),
    short_data=True)

# ---- region_MQ.py ----

PHONE_METADATA_MQ = PhoneMetadata(id='MQ', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[13]\\d(?:\\d(?:\\d(?:\\d{2})?)?)?', possible_length=(2, 3, 4, 6)),
    toll_free=PhoneNumberDesc(national_number_pattern='1(?:12|[578])|3[01]\\d\\d', example_number='15', possible_length=(2, 3, 4)),
    premium_rate=PhoneNumberDesc(national_number_pattern='3[2469]\\d\\d', example_number='3200', possible_length=(4,)),
    emergency=PhoneNumberDesc(national_number_pattern='1(?:12|[578])', example_number='15', possible_length=(2, 3)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:12|[578])|(?:118[02-9]|3[0-2469])\\d\\d', example_number='15', possible_length=(2, 3, 4, 6)),
    standard_rate=PhoneNumberDesc(national_number_pattern='118\\d{3}', example_number='118000', possible_length=(6,)),
    short_data=True)

# ---- region_MR.py ----

PHONE_METADATA_MR = PhoneMetadata(id='MR', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d', possible_length=(2,)),
    toll_free=PhoneNumberDesc(national_number_pattern='1[78]', example_number='17', possible_length=(2,)),
    emergency=PhoneNumberDesc(national_number_pattern='1[78]', example_number='17', possible_length=(2,)),
    short_code=PhoneNumberDesc(national_number_pattern='1[78]', example_number='17', possible_length=(2,)),
    short_data=True)

# ---- region_MS.py ----

PHONE_METADATA_MS = PhoneMetadata(id='MS', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[29]\\d\\d', possible_length=(3,)),
    toll_free=PhoneNumberDesc(national_number_pattern='9(?:11|88|99)', example_number='911', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='9(?:11|99)', example_number='911', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='211|9(?:11|88|99)', example_number='211', possible_length=(3,)),
    short_data=True)

# ---- region_MT.py ----

PHONE_METADATA_MT = PhoneMetadata(id='MT', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d\\d(?:\\d{3})?', possible_length=(3, 6)),
    toll_free=PhoneNumberDesc(national_number_pattern='11(?:2|6\\d{3})', example_number='112', possible_length=(3, 6)),
    emergency=PhoneNumberDesc(national_number_pattern='112', example_number='112', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='11(?:2|6(?:000|1(?:11|23)))', example_number='112', possible_length=(3, 6)),
    short_data=True)

# ---- region_MU.py ----

PHONE_METADATA_MU = PhoneMetadata(id='MU', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[189]\\d{2,4}', possible_length=(3, 4, 5)),
    toll_free=PhoneNumberDesc(national_number_pattern='11[45]|99[59]', example_number='114', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='11[45]|99[59]', example_number='114', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='1\\d{2,4}|(?:8\\d\\d|99)\\d', example_number='100', possible_length=(3, 4, 5)),
    short_data=True)

# ---- region_MV.py ----

PHONE_METADATA_MV = PhoneMetadata(id='MV', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[14]\\d{2,3}', possible_length=(3, 4)),
    toll_free=PhoneNumberDesc(national_number_pattern='1(?:02|1[89])', example_number='102', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='1(?:02|1[89])', example_number='102', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:[0-37-9]|[4-6]\\d)\\d|4040|1[45]1', example_number='100', possible_length=(3, 4)),
    carrier_specific=PhoneNumberDesc(national_number_pattern='1[45]1', example_number='141', possible_length=(3,)),
    short_data=True)

# ---- region_MW.py ----

PHONE_METADATA_MW = PhoneMetadata(id='MW', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[189]\\d\\d(?:\\d{2})?', possible_length=(3, 5)),
    toll_free=PhoneNumberDesc(national_number_pattern='199|99[7-9]', example_number='199', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='199|99[7-9]', example_number='199', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='199|80400|99[7-9]', example_number='199', possible_length=(3, 5)),
    carrier_specific=PhoneNumberDesc(national_number_pattern='804\\d\\d', example_number='80400', possible_length=(5,)),
    sms_services=PhoneNumberDesc(national_number_pattern='804\\d\\d', example_number='80400', possible_length=(5,)),
    short_data=True)

# ---- region_MX.py ----

PHONE_METADATA_MX = PhoneMetadata(id='MX', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[0579]\\d{2,4}', possible_length=(3, 4, 5)),
    toll_free=PhoneNumberDesc(national_number_pattern='0(?:6[0568]|80)|911', example_number='060', possible_length=(3,)),
    premium_rate=PhoneNumberDesc(national_number_pattern='(?:530\\d|776)\\d', example_number='7760', possible_length=(4, 5)),
    emergency=PhoneNumberDesc(national_number_pattern='0(?:6[0568]|80)|911', example_number='060', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='0[1-9]\\d|53053|7766|911', example_number='010', possible_length=(3, 4, 5)),
    carrier_specific=PhoneNumberDesc(national_number_pattern='0(?:[249]0|[35][01])', example_number='020', possible_length=(3,)),
    short_data=True)

# ---- region_MY.py ----

PHONE_METADATA_MY = PhoneMetadata(id='MY', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[1369]\\d{2,4}', possible_length=(3, 4, 5)),
    toll_free=PhoneNumberDesc(national_number_pattern='112|999', example_number='112', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='112|999', example_number='112', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:0[01348]|1(?:[02]|1[128]|311)|2(?:0[125]|[13-6]|2\\d{0,2})|(?:3[1-35-79]|7[45])\\d\\d?|5(?:454|5\\d\\d?|77|888|999?)|8(?:18?|2|8[18])|9(?:[124]\\d?|68|71|9[0679]))|66628|99[1-469]|13[5-7]|(?:1(?:0[569]|309|5[12]|7[136-9]|9[03])|3[23679]\\d\\d)\\d', example_number='100', possible_length=(3, 4, 5)),
    standard_rate=PhoneNumberDesc(national_number_pattern='666\\d\\d', example_number='66600', possible_length=(5,)),
    sms_services=PhoneNumberDesc(national_number_pattern='(?:3[23679]\\d|666)\\d\\d', example_number='32000', possible_length=(5,)),
    short_data=True)

# ---- region_MZ.py ----

PHONE_METADATA_MZ = PhoneMetadata(id='MZ', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d{2,3}', possible_length=(3, 4)),
    toll_free=PhoneNumberDesc(national_number_pattern='1(?:1[79]|9[78])', example_number='117', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='1(?:1[79]|9[78])', example_number='117', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:[02-5]\\d\\d|1[79]|9[78])', example_number='117', possible_length=(3, 4)),
    short_data=True)

# ---- region_NA.py ----

PHONE_METADATA_NA = PhoneMetadata(id='NA', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[19]\\d{2,4}', possible_length=(3, 4, 5)),
    toll_free=PhoneNumberDesc(national_number_pattern='10111', example_number='10111', possible_length=(5,)),
    emergency=PhoneNumberDesc(national_number_pattern='10111', example_number='10111', possible_length=(5,)),
    short_code=PhoneNumberDesc(national_number_pattern='(?:10|93)111|(?:1\\d|9)\\d\\d', example_number='900', possible_length=(3, 4, 5)),
    short_data=True)

# ---- region_NC.py ----

PHONE_METADATA_NC = PhoneMetadata(id='NC', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[135]\\d{1,3}', possible_length=(2, 3, 4)),
    toll_free=PhoneNumberDesc(national_number_pattern='1(?:0(?:00|1[23]|3[0-2]|8\\d)|[5-8])|363\\d|577', example_number='15', possible_length=(2, 3, 4)),
    emergency=PhoneNumberDesc(national_number_pattern='1[5-8]', example_number='15', possible_length=(2,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:0(?:0[06]|1[02-46]|20|3[0-25]|42|5[058]|77|88)|[5-8])|3631|5[6-8]\\d', example_number='15', possible_length=(2, 3, 4)),
    standard_rate=PhoneNumberDesc(national_number_pattern='5(?:67|88)', example_number='567', possible_length=(3,)),
    short_data=True)

# ---- region_NE.py ----

PHONE_METADATA_NE = PhoneMetadata(id='NE', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[1-3578]\\d(?:\\d(?:\\d{3})?)?', possible_length=(2, 3, 6)),
    toll_free=PhoneNumberDesc(national_number_pattern='1(?:18|[578])|723\\d{3}', example_number='15', possible_length=(2, 3, 6)),
    emergency=PhoneNumberDesc(national_number_pattern='1(?:18|[578])|723141', example_number='15', possible_length=(2, 3, 6)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:0[01]|1[128]|2[034]|3[013]|[46]0|55?|[78])|222|333|555|723141|888', example_number='15', possible_length=(2, 3, 6)),
    carrier_specific=PhoneNumberDesc(national_number_pattern='1(?:0[01]|1[12]|2[034]|3[013]|[46]0|55)|222|333|555|888', example_number='100', possible_length=(3,)),
    short_data=True)

# ---- region_NF.py ----

PHONE_METADATA_NF = PhoneMetadata(id='NF', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='9\\d\\d', possible_length=(3,)),
    toll_free=PhoneNumberDesc(national_number_pattern='9(?:11|55|77)', example_number='911', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='9(?:11|55|77)', example_number='911', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='9(?:11|55|77)', example_number='911', possible_length=(3,)),
    short_data=True)

# ---- region_NG.py ----

PHONE_METADATA_NG = PhoneMetadata(id='NG', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[14]\\d\\d(?:\\d{2})?', possible_length=(3, 5)),
    toll_free=PhoneNumberDesc(national_number_pattern='199', example_number='199', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='199', example_number='199', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='199|40700', example_number='199', possible_length=(3, 5)),
    carrier_specific=PhoneNumberDesc(national_number_pattern='407\\d\\d', example_number='40700', possible_length=(5,)),
    sms_services=PhoneNumberDesc(national_number_pattern='407\\d\\d', example_number='40700', possible_length=(5,)),
    short_data=True)

# ---- region_NI.py ----

PHONE_METADATA_NI = PhoneMetadata(id='NI', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[12467]\\d{2,3}', possible_length=(3, 4)),
    toll_free=PhoneNumberDesc(national_number_pattern='1(?:1[58]|2[08])|737\\d', example_number='115', possible_length=(3, 4)),
    emergency=PhoneNumberDesc(national_number_pattern='1(?:1[58]|2[08])', example_number='115', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:1[58]|200)|4878|7(?:010|373)|12[0158]|(?:19|[267]1)00', example_number='115', possible_length=(3, 4)),
    short_data=True)

# ---- region_NL.py ----

PHONE_METADATA_NL = PhoneMetadata(id='NL', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[1349]\\d\\d(?:\\d(?:\\d{2})?)?', possible_length=(3, 4, 6)),
    toll_free=PhoneNumberDesc(national_number_pattern='11(?:2|6\\d{3})|911', example_number='112', possible_length=(3, 6)),
    emergency=PhoneNumberDesc(national_number_pattern='112|911', example_number='112', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:1(?:2|6(?:00[06]|1(?:11|23)))|2(?:0[0-4]|3[34]|44)|3[03-9]\\d|400|8(?:[02-9]\\d|1[0-79]))|[34]000|911', example_number='112', possible_length=(3, 4, 6)),
    carrier_specific=PhoneNumberDesc(national_number_pattern='120\\d', example_number='1200', possible_length=(4,)),
    sms_services=PhoneNumberDesc(national_number_pattern='[34]00\\d', example_number='3000', possible_length=(4,)),
    short_data=True)

# ---- region_NO.py ----

PHONE_METADATA_NO = PhoneMetadata(id='NO', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[01]\\d{2,5}', possible_length=(3, 4, 5, 6)),
    toll_free=PhoneNumberDesc(national_number_pattern='11(?:[023]|6\\d{3})', example_number='110', possible_length=(3, 6)),
    emergency=PhoneNumberDesc(national_number_pattern='11[023]', example_number='110', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='04\\d{3}|1(?:1(?:[0239]|61(?:1[17]|23))|2[048]|4(?:12|[59])|7[57]|8\\d\\d|90)', example_number='110', possible_length=(3, 4, 5, 6)),
    sms_services=PhoneNumberDesc(national_number_pattern='04\\d{3}', example_number='04000', possible_length=(5,)),
    short_data=True)

# ---- region_NP.py ----

PHONE_METADATA_NP = PhoneMetadata(id='NP', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d{2,3}', possible_length=(3, 4)),
    toll_free=PhoneNumberDesc(national_number_pattern='1(?:0[0-36]|12)|1(?:09|11)\\d', example_number='100', possible_length=(3, 4)),
    emergency=PhoneNumberDesc(national_number_pattern='1(?:0[0-3]|12)', example_number='100', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:0(?:[0-36]|98)|1(?:1[1-4]|2))', example_number='100', possible_length=(3, 4)),
    short_data=True)

# ---- region_NR.py ----

PHONE_METADATA_NR = PhoneMetadata(id='NR', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d\\d', possible_length=(3,)),
    toll_free=PhoneNumberDesc(national_number_pattern='11[0-2]', example_number='110', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='11[0-2]', example_number='110', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:1[0-2]|23|92)', example_number='110', possible_length=(3,)),
    short_data=True)

# ---- region_NU.py ----

PHONE_METADATA_NU = PhoneMetadata(id='NU', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[019]\\d\\d', possible_length=(3,)),
    toll_free=PhoneNumberDesc(national_number_pattern='999', example_number='999', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='999', example_number='999', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='01[05]|101|999', example_number='010', possible_length=(3,)),
    carrier_specific=PhoneNumberDesc(national_number_pattern='010', example_number='010', possible_length=(3,)),
    short_data=True)

# ---- region_NZ.py ----

PHONE_METADATA_NZ = PhoneMetadata(id='NZ', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='\\d{3,4}', possible_length=(3, 4)),
    toll_free=PhoneNumberDesc(national_number_pattern='111', example_number='111', possible_length=(3,)),
    premium_rate=PhoneNumberDesc(national_number_pattern='018', example_number='018', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='111', example_number='111', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='018|1(?:(?:1|37)1|(?:23|94)4|7[03]7)|[2-57-9]\\d{2,3}|6(?:161|26[0-3]|742)', example_number='018', possible_length=(3, 4)),
    sms_services=PhoneNumberDesc(national_number_pattern='018|(?:1(?:23|37|7[03]|94)|6(?:[12]6|74))\\d|[2-57-9]\\d{2,3}', example_number='018', possible_length=(3, 4)),
    short_data=True)

# ---- region_OM.py ----

PHONE_METADATA_OM = PhoneMetadata(id='OM', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[19]\\d{3}', possible_length=(4,)),
    toll_free=PhoneNumberDesc(national_number_pattern='1444|999\\d', example_number='1444', possible_length=(4,)),
    emergency=PhoneNumberDesc(national_number_pattern='1444|9999', example_number='1444', possible_length=(4,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:111|222|4(?:4[0-5]|50|66|7[7-9])|51[0-8])|9999|1(?:2[3-5]|3[0-2]|50)\\d', example_number='1111', possible_length=(4,)),
    short_data=True)

# ---- region_PA.py ----

PHONE_METADATA_PA = PhoneMetadata(id='PA', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[19]\\d\\d', possible_length=(3,)),
    toll_free=PhoneNumberDesc(national_number_pattern='911', example_number='911', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='911', example_number='911', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='10[2-4]|911', example_number='102', possible_length=(3,)),
    short_data=True)

# ---- region_PE.py ----

PHONE_METADATA_PE = PhoneMetadata(id='PE', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d\\d', possible_length=(3,)),
    toll_free=PhoneNumberDesc(national_number_pattern='1(?:05|1[67])', example_number='105', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='1(?:05|1[67])', example_number='105', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:05|1[67])', example_number='105', possible_length=(3,)),
    short_data=True)

# ---- region_PF.py ----

PHONE_METADATA_PF = PhoneMetadata(id='PF', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d', possible_length=(2,)),
    toll_free=PhoneNumberDesc(national_number_pattern='1[578]', example_number='15', possible_length=(2,)),
    emergency=PhoneNumberDesc(national_number_pattern='1[578]', example_number='15', possible_length=(2,)),
    short_code=PhoneNumberDesc(national_number_pattern='1[578]', example_number='15', possible_length=(2,)),
    short_data=True)

# ---- region_PG.py ----

PHONE_METADATA_PG = PhoneMetadata(id='PG', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[01]\\d{2,6}', possible_length=(3, 4, 5, 6, 7)),
    toll_free=PhoneNumberDesc(national_number_pattern='000|11[01]', example_number='000', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='000|11[01]', example_number='000', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='000|1(?:1[01]|5\\d\\d|6\\d{2,5})', example_number='000', possible_length=(3, 4, 5, 6, 7)),
    sms_services=PhoneNumberDesc(national_number_pattern='16\\d{2,5}', example_number='1600', possible_length=(4, 5, 6, 7)),
    short_data=True)

# ---- region_PH.py ----

PHONE_METADATA_PH = PhoneMetadata(id='PH', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[19]\\d\\d', possible_length=(3,)),
    toll_free=PhoneNumberDesc(national_number_pattern='11[27]|911', example_number='112', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='11[27]|911', example_number='112', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='11[27]|911', example_number='112', possible_length=(3,)),
    short_data=True)

# ---- region_PK.py ----

PHONE_METADATA_PK = PhoneMetadata(id='PK', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d{1,3}', possible_length=(2, 3, 4)),
    toll_free=PhoneNumberDesc(national_number_pattern='1(?:1(?:2\\d?|5)|[56])', example_number='15', possible_length=(2, 3, 4)),
    emergency=PhoneNumberDesc(national_number_pattern='1(?:1(?:22?|5)|[56])', example_number='15', possible_length=(2, 3, 4)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:122|3[014]|[56])|11[2457-9]', example_number='15', possible_length=(2, 3, 4)),
    short_data=True)

# ---- region_PL.py ----

PHONE_METADATA_PL = PhoneMetadata(id='PL', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[19]\\d\\d(?:\\d{2,3})?', possible_length=(3, 5, 6)),
    toll_free=PhoneNumberDesc(national_number_pattern='11(?:2|6\\d{3})|99[7-9]', example_number='112', possible_length=(3, 6)),
    emergency=PhoneNumberDesc(national_number_pattern='112|99[7-9]', example_number='112', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:1(?:2|61(?:11|23)|891[23])|9\\d{3})|9(?:8[4-7]|9[1-9])|11[68]000', example_number='112', possible_length=(3, 5, 6)),
    short_data=True)

# ---- region_PM.py ----

PHONE_METADATA_PM = PhoneMetadata(id='PM', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[13]\\d(?:\\d\\d(?:\\d{2})?)?', possible_length=(2, 4, 6)),
    toll_free=PhoneNumberDesc(national_number_pattern='1[578]|310[0-245]|3(?:0\\d|1[1-689])\\d', example_number='15', possible_length=(2, 4)),
    premium_rate=PhoneNumberDesc(national_number_pattern='3[2469]\\d\\d', example_number='3200', possible_length=(4,)),
    emergency=PhoneNumberDesc(national_number_pattern='1[578]', example_number='15', possible_length=(2,)),
    short_code=PhoneNumberDesc(national_number_pattern='1[578]|31(?:0[0-5]|[1-689]\\d)|(?:118[02-9]|3[02469])\\d\\d', example_number='15', possible_length=(2, 4, 6)),
    standard_rate=PhoneNumberDesc(national_number_pattern='118\\d{3}', example_number='118000', possible_length=(6,)),
    carrier_specific=PhoneNumberDesc(national_number_pattern='3103', example_number='3103', possible_length=(4,)),
    short_data=True)

# ---- region_PR.py ----

PHONE_METADATA_PR = PhoneMetadata(id='PR', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='9\\d\\d', possible_length=(3,)),
    toll_free=PhoneNumberDesc(national_number_pattern='9(?:11|88)', example_number='911', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='911', example_number='911', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='9(?:11|88)', example_number='911', possible_length=(3,)),
    short_data=True)

# ---- region_PS.py ----

PHONE_METADATA_PS = PhoneMetadata(id='PS', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d{2,3}', possible_length=(3, 4)),
    toll_free=PhoneNumberDesc(national_number_pattern='1(?:0[0-2]|66)', example_number='100', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='10[0-2]', example_number='100', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:0[0-2]|122|44|66|99)', example_number='100', possible_length=(3, 4)),
    carrier_specific=PhoneNumberDesc(national_number_pattern='112\\d', example_number='1120', possible_length=(4,)),
    short_data=True)

# ---- region_PT.py ----

PHONE_METADATA_PT = PhoneMetadata(id='PT', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d\\d(?:\\d(?:\\d{2})?)?', possible_length=(3, 4, 6)),
    toll_free=PhoneNumberDesc(national_number_pattern='11[257]|1(?:16\\d\\d|5[1589]|8[279])\\d', example_number='112', possible_length=(3, 4, 6)),
    emergency=PhoneNumberDesc(national_number_pattern='11[25]', example_number='112', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:0(?:45|5[01])|1(?:[2578]|600[06])|4(?:1[45]|4)|583|6(?:1[0236]|3[02]|9[169]))|1(?:1611|59)1|1[068]78|1[08]9[16]|1(?:0[1-38]|40|5[15]|6[258]|82)0', example_number='112', possible_length=(3, 4, 6)),
    short_data=True)

# ---- region_PW.py ----

PHONE_METADATA_PW = PhoneMetadata(id='PW', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='9\\d\\d', possible_length=(3,)),
    toll_free=PhoneNumberDesc(national_number_pattern='911', example_number='911', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='911', example_number='911', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='911', example_number='911', possible_length=(3,)),
    short_data=True)

# ---- region_PY.py ----

PHONE_METADATA_PY = PhoneMetadata(id='PY', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[12459]\\d\\d(?:\\d{3,4})?', possible_length=(3, 6, 7)),
    toll_free=PhoneNumberDesc(national_number_pattern='128|911', example_number='128', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='128|911', example_number='128', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='[1245][01]\\d{5}|(?:1[1-9]|[245]0\\d{3})\\d|911', example_number='110', possible_length=(3, 6, 7)),
    carrier_specific=PhoneNumberDesc(national_number_pattern='[1245][01]\\d{5}|[245]0\\d{4}', example_number='200000', possible_length=(6, 7)),
    sms_services=PhoneNumberDesc(national_number_pattern='[1245][01]\\d{5}|[245]0\\d{4}', example_number='200000', possible_length=(6, 7)),
    short_data=True)

# ---- region_QA.py ----

PHONE_METADATA_QA = PhoneMetadata(id='QA', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[129]\\d{2,4}', possible_length=(3, 4, 5)),
    toll_free=PhoneNumberDesc(national_number_pattern='99\\d', example_number='990', possible_length=(3,)),
    premium_rate=PhoneNumberDesc(national_number_pattern='900', example_number='900', possible_length=(3,)),
    emergency=PhoneNumberDesc(national_number_pattern='999', example_number='999', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='9(?:00|[19]\\d)|(?:1|20|9[27]\\d)\\d\\d', example_number='100', possible_length=(3, 4, 5)),
    short_data=True)

# ---- region_RE.py ----

PHONE_METADATA_RE = PhoneMetadata(id='RE', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='1\\d\\d?', possible_length=(2, 3)),
    toll_free=PhoneNumberDesc(national_number_pattern='1(?:12|[578])', example_number='15', possible_length=(2, 3)),
    emergency=PhoneNumberDesc(national_number_pattern='1(?:12|[578])', example_number='15', possible_length=(2, 3)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:12|[578])', example_number='15', possible_length=(2, 3)),
    short_data=True)

# ---- region_RO.py ----

PHONE_METADATA_RO = PhoneMetadata(id='RO', country_code=None, international_prefix=None,
    general_desc=PhoneNumberDesc(national_number_pattern='[18]\\d{2,5}', possible_length=(3, 4, 5, 6)),
    toll_free=PhoneNumberDesc(national_number_pattern='11(?:[23]|6\\d{3})', example_number='112', possible_length=(3, 6)),
    premium_rate=PhoneNumberDesc(national_number_pattern='(?:1(?:18[39]|[24])|8[48])\\d\\d', example_number='1200', possible_length=(4, 6)),
    emergency=PhoneNumberDesc(national_number_pattern='112', example_number='112', possible_length=(3,)),
    short_code=PhoneNumberDesc(national_number_pattern='1(?:1(?:[23]|6(?:000|1(?:11|23))|8(?:(?:01|8[18])1|119|[23]00|932))|[24]\\d\\d|9(?:0(?:00|19)|1[19]|21|3[02]|5[178]))|8[48]\\d\\d', example_number='112', possible_length=(3, 4, 5, 6)),
    sms_services=PhoneNumberDesc(national_number_pattern='113|(?:1[24]|8[48])\\d\\d', example_number='113', possible_length=(3, 4)),
    short_data=True)
