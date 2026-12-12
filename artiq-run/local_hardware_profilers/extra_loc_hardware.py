loc_hardware = {

# --------------------------------------dds_ch-------------------------------------------------
    "main_dds":{
        "device_db_name": "urukul0_ch1",
        # "type": "dds",
        # "kwargs": {
            # "default": {
            #     "freq": 10e6 ,
            #     "attn": 10,
            # },
        # },
        # "description": "for main scan channel",
    },

    # "precise_dds":{
    #     "device_db_name": "urukul2_ch0",
    #     "type": "dds_9912",
    #     "kwargs": {
    #         "default": {
    #             "freq": 305e6 ,
    #             "attn": 0,
    #         },
    #     },
    #     "description": "for precise scan channel",        
    # },

    # "test_dds":{
    #     "device_db_name": "urukul0_ch0",
    #     "type": "dds",
    #     "kwargs": {
    #         "default": {
    #             "freq": 10e6 ,
    #             "attn": 0,
    #         },
    #     },
    #     "description": "for test scan channel",        
    # },
# ------------------------------------dds_swi------------------------------------------------
    "main_dds_ttl":{
        # "device_db_name": "ttl_urukul0_sw3",
        # "type": "ttl",
        "kwargs": {
            "default":{ 
                "switch": False,
            },
        },
        # "description": "for main scan channel switch",
    },

#     "precise_dds_ttl":{
#         "device_db_name": "ttl_urukul2_sw0",
#         "type": "ttl",
#         "kwargs": {
#             "default":{ 
#                 "switch": True,
#             },
#         },
#         "description": "for precise scan channel switch",
#     },

#     "test_dds_ttl":{
#         "device_db_name": "ttl_urukul0_sw0",
#         "type": "ttl",
#         "kwargs": {
#             "default":{ 
#                 "switch": True,
#             },
#         },
#         "description": "for test scan channel switch",
#     },
# # -------------------------------------ttl------------------------------------------------
#     "main_scan_ttl_trig":{
#         "device_db_name": "ttl11",
#         "type": "ttl",
#         "kwargs": {
#             "default":{ 
#                 "switch": False,
#             },
#         },
#         "description": "for main scan channel trigger",
#     },

#     "frequency_counter_trigger":{
#         "device_db_name": "ttl8",
#         "type": "ttl",
#         "kwargs": {
#             "default":{ 
#                 "switch": False,
#             },
#         },
#         "description": "for main scan channel trigger",
#     }
}