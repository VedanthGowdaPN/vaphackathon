# ESP32-S3-WROOM-1 Controller & 24 V Industrial Rail Spec
- ESP32-S3 MCU: Dual-core Xtensa LX7 up to 240 MHz, 512 KB internal SRAM, up to 16 MB external QSPI Flash, 2.4 GHz Wi-Fi (802.11 b/g/n), BLE 5.0.
- ESP32-S3 supply VDD = 3.0 V to 3.6 V (3.3 V nominal), brownout detector 2.44 V to 3.10 V, GPIO max 40 mA (<= 20 mA recommended), deep-sleep current ~7 uA with ULP RISC-V coprocessor, industrial temp -40 C to +85 C.
- ESP32-S3 ADC conflict: Two 12-bit SAR ADCs (ADC1 & ADC2, 20 channels, 0–3.1 V span); reading ADC2 pins while Wi-Fi STA/AP is active returns ESP_ERR_TIMEOUT because ADC2 shares the RF frontend—use ADC1 (GPIO1..GPIO10) for thermistors/bus dividers.
- 24 V industrial bus rail: nominal 24.0 V; < 20.0 V triggers brownout WARNING, < 18.0 V triggers CRITICAL fault.
