from artiq.experiment import *
from loc_hardware import loc_hardware

class init_loc_hardware(EnvExperiment):
    def build(self):
        self.setattr_device('core')
        self.setattr_device('scheduler')
        self.loc_hardware = loc_hardware
        self.ttl_lines = []
        self.cpld_lines = []
        self.cpld9912_lines = []
        self.dds_lines = []
        self.dds_lines_9912 = []

    def prepare(self):
        self.prepare_ttl()
        self.prepare_dds()
        self.prepare_dds_9912()


    def prepare_ttl(self):
        for index,name in enumerate(self.loc_hardware):
            device = self.loc_hardware[name]
            if device['type'] == 'ttl':
                dev_db = self.get_device(device['device_db_name'])
                setattr(self, name, dev_db)
                try:
                    switch = device['kwargs']['default']['switch']
                except KeyError:
                    raise('no default value')
                self.ttl_lines.append((dev_db, switch))
                print(f"ttl: {name}, device_db_name: {device['device_db_name']}, switch: {switch}")


    def prepare_dds(self):
        cpld_num_list = []
        for index,name in enumerate(self.loc_hardware):
            device = self.loc_hardware[name]
            if device['type'] == 'dds':
                dev_db = self.get_device(device['device_db_name'])
                setattr(self, name, dev_db)
                cpld_number = int(device['device_db_name'].partition('urukul')[2].partition('_ch')[0])
                if cpld_number not in cpld_num_list:
                    cpld_num_list.append(cpld_number)
                    self.cpld_lines.append(dev_db.cpld)
                try:
                    freq = float(device['kwargs']['default']['freq'])
                    attn = float(device['kwargs']['default']['attn'])
                    ch = int(device["device_db_name"][-1])
                except KeyError:
                    raise('no default value')
                self.dds_lines.append((dev_db, freq, attn, ch))
                print(f"dds: {name}, device_db_name: {device['device_db_name']}, freq: {freq}, attn: {attn}, ch: {ch}")

    def prepare_dds_9912(self):
        cpld_num_list = []
        for index,name in enumerate(self.loc_hardware):
            device = self.loc_hardware[name]
            if device['type'] == 'dds_9912':
                dev_db = self.get_device(device['device_db_name'])
                setattr(self, name, dev_db)
                cpld_number = int(device['device_db_name'].partition('urukul')[2].partition('_ch')[0])
                if cpld_number not in cpld_num_list:
                    cpld_num_list.append(cpld_number)
                    self.cpld9912_lines.append(dev_db.cpld)
                try:
                    freq = float(device['kwargs']['default']['freq'])
                    attn = float(device['kwargs']['default']['attn'])
                    ch = int(device["device_db_name"][-1])
                except KeyError:
                    raise('no default value')
                self.dds_lines_9912.append((dev_db, freq, attn, ch))
                print(f"dds9912: {name}, device_db_name: {device['device_db_name']}, freq: {freq}, attn: {attn}, ch: {ch}")


    def run(self):
        self.init_ttl()
        self.init_dds()
        self.init_dds_9912()

    @kernel
    def init_ttl(self):
        self.core.reset()
        self.core.break_realtime()
        for ttl, default_switch in self.ttl_lines:
            if default_switch:
                ttl.on()
            else:
                ttl.off()
            delay(1*ms)

    @kernel
    def init_dds(self):
        self.core.break_realtime()
        if self.cpld_lines:
            for cpld in self.cpld_lines:
                cpld.init()
                self.core.break_realtime()
        for dds, freq, attn, ch in self.dds_lines:
            # dds.cpld.init()
            # self.core.break_realtime()
            dds.init()
            delay(1*ms)
            dds.cpld.set_att(ch, attn)
            delay(1*ms)
            dds.set(freq)
            delay(1*ms)

    @kernel
    def init_dds_9912(self):
        self.core.break_realtime()
        if self.cpld9912_lines:
            for cpld in self.cpld9912_lines:
                cpld.init()
                self.core.break_realtime()
        for dds, freq, attn, ch in self.dds_lines_9912:
            # dds.cpld.init()
            # self.core.break_realtime()
            dds.init()
            delay(1*ms)
            dds.cpld.set_att(ch, attn)
            delay(1*ms)
            dds.set(freq)
            delay(1*ms)

        
