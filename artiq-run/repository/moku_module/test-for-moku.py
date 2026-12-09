from artiq.experiment import *

class double_ttl(EnvExperiment):
    def build(self):
        print("start build")
        self.setattr_device('core')
        self.setattr_device('scheduler')

        setattr(self, 'trig1', self.get_device('ttl8'))
        setattr(self, 'trig2', self.get_device('ttl9'))
        self.cycle = 100
        self.pulse_length_us = 100
        print("end build")



    def run(self):
        print("start run")
        self.run_kernel()


    @kernel
    def run_kernel(self):
        self.core.reset()
        self.core.break_realtime()
        for i in range(self.cycle):
            with sequential:
                with parallel:
                    self.trig1.pulse(self.pulse_length_us * us)
                    delay(25*ms)
            # delay(1*ms)
        # self.trig1.pulse(self.pulse_length_us * us)
        # delay(1*ms)
        self.trig2.pulse(self.pulse_length_us * us)