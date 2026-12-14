"""WindFreak 微波源测试脚本

测试内容：
  1. ensure_ready — 外参考 10MHz + 固定点频模式
  2. set_freq_power / set_freq / set_power — 本地缓存 + 去 PLL 轮询
  3. load_sweep_points — 2 点线性扫描配置
  4. set_sweep_trigger_mode — TTL 触发扫描模式
  5. set_fixed_point_mode — 切回固定点频
  6. _validate_sweep_list — 非法点数校验
"""

from WindFreakUW import create_UwSg, WindFreakUWConfig, UW_Ext_hardware

wf_config = WindFreakUWConfig(
    channel=UW_Ext_hardware['WindFreakUW']['UWHardware']['uw78']
)
wf_config2 = WindFreakUWConfig(
    channel=UW_Ext_hardware['WindFreakUW']['UWHardware']['uw76']
)
intiate=5e9
diff = 9999999+1
# 1e7
offset = intiate+3
wg = create_UwSg(wf_config)
wg2 = create_UwSg(wf_config2)
freq_list_1=[offset, offset + diff]
freq_list_2=[4.99e9,5.03e9]
# ============================================================
# 1. 就绪检查 → 外参考 10MHz + 固定点频模式
# ============================================================
print("\n===== 1. 就绪检查 =====")
wg.ensure_ready()
wg2.ensure_ready()

# ============================================================
# 2. 点频模式：基本设频测试 (本地缓存，无额外查询)
# ============================================================
print("\n===== 2. 点频模式 =====")

wg.set_power(0)
freqs = [5.0e9, 5.01e9, 4.99e9]
for f in freqs:
    wg.set_freq(f)
    cached_f, cached_p = wg.check_freq_power()
    # input(f"  缓存: {cached_f / 1e9:.6f} GHz, {cached_p:.2f} dBm")

# 同频不重复通讯
print("  重复设 4.99 GHz (应跳过):")
wg.set_freq(4.99e9)

# 单独改功率
wg.set_power(-15)
cached_f, cached_p = wg.check_freq_power()
print(f"  改功率后缓存: {cached_f / 1e9:.6f} GHz, {cached_p:.2f} dBm")

# ============================================================
# 3a. 扫描列表：仅频率 2 点线性 sweep
# ============================================================
print("\n===== 3a. load_sweep_points (仅频率) =====")
wg.load_sweep_points(freq_list_2)
# input("  列表已加载, 当前频率应为第一点 100 MHz")

# ============================================================
# 3b. 扫描列表：频率 + 功率
# ============================================================
print("\n===== 3b. load_sweep_points (频率+功率) =====")
wg.load_sweep_points(freq_list_1, power_list_dBm=[-10, -5])
# input("  列表已加载: 100 MHz/-10 dBm → 150 MHz/-5 dBm")

# ============================================================
# 4. 开启 TTL 触发扫描模式
# ============================================================
print("\n===== 4. set_sweep_trigger_mode =====")
wg.set_sweep_trigger_mode()
wg.read_trig_level()
print("  已开启 TTL 触发扫描 (高电平触发, Y1)")
input("  > 给一个 TTL 高电平脉冲，然后按 Enter...")
wg.read_trig_level()

# ============================================================
# 5. 切回固定点频模式
# ============================================================
print("\n===== 5. set_fixed_point_mode =====")
wg.set_fixed_point_mode()
print("  已切回固定点频模式")

# 验证可以正常设频
wg.set_freq(5.08e9)
print(f"  设为 5.08 GHz, 缓存确认: {wg.check_freq_power()[0] / 1e9:.6f} GHz")

# ============================================================
# 6. 非法点数校验
# ============================================================
print("\n===== 6. 非法点数校验 =====")
try:
    wg.load_sweep_points([5.0e9])        # 1 点
except ValueError as e:
    print(f"  1 点触发错误 ✓: {e}")

try:
    wg.load_sweep_points([5.0e9, 5.05e9, 5.1e9])  # 3 点
except ValueError as e:
    print(f"  3 点触发错误 ✓: {e}")

# ============================================================
# 7. 模式切换来回
# ============================================================
print("\n===== 7. 来回模式切换 =====")
wg.load_sweep_points([7e7, 4e7])
wg.set_sweep_trigger_mode()
print("  → sweep trigger 模式")
# input("  > 触发一次后按 Enter...")

wg.set_fixed_point_mode()
print("  → 固定点频模式")
wg.set_freq(5.0e7)
print(f"  → 恢复 5.0 GHz, 缓存 {wg.check_freq_power()[0] / 1e9:.6f} GHz")

# ============================================================
# 清理
# ============================================================
wg.set_output_state(on=False)
print("\n===== 测试完成 =====")
print(wg._ch.lock_status)
