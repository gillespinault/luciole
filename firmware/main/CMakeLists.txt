idf_component_register(
    SRCS "main.c" "carte.c" "soft_i2c.c"
    INCLUDE_DIRS "."
    REQUIRES driver esp_driver_gpio esp_driver_usb_serial_jtag esp_adc esp_wifi nvs_flash esp_timer esp_event esp_netif
)
