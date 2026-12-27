[![Validate](https://github.com/LeeRichardsonUK/duracell_dura_i/actions/workflows/validate.yaml/badge.svg)](https://github.com/LeeRichardsonUK/duracell_dura_i/actions/workflows/validate.yaml)
# Introduction
This is a [Home Assistant](https://www.home-assistant.io/) integration for a [Duracell Dura-i Inverter](https://duracellenergy.com/en/products/dura-i-hybrid-inverter/) via their https://monitoring.duracellenergy.com website.
Provides access to most of the inverter's sensors and allows changing of charge and discharge slots. I created it to allow [Predbat](https://github.com/springfall2008/batpred) control over my inverter without requiring any extra hardware.

<!-- ha-marketplace:exclude-start -->
## How to install
There are multiple ways of installing the integration. Once you've installed it, you'll need to [setup your account](#how-to-setup) before the integration can be used.

### Marketplace
[![hacs_badge](https://img.shields.io/badge/HACS-Default-41BDF5.svg?style=for-the-badge)](https://github.com/hacs/integration)

This integration can be installed directly via Marketplace. To install:

* [Add the repository](https://my.home-assistant.io/redirect/hacs_repository/?owner=LeeRichardsonUK&repository=duracell_dura_i&category=integration) to your Marketplace installation
* Click `Download`

### Manual
You should take the latest [published release](https://github.com/LeeRichardsonUK/duracell_dura_i/releases). The current state of `develop` will be in flux and therefore possibly subject to change.

To install, place the contents of `custom_components` into the `<config directory>/custom_components` folder of your Home Assistant installation. Once installed, don't forget to restart your home assistant instance for the integration to be picked up.
<!-- ha-marketplace:exclude-end -->

## How to setup
### Create an acccount on https://monitoring.duracellenergy.com/
You can skip this section if you already have an account. Otherwise, follow the [link](https://monitoring.duracellenergy.com/) and register for an account. The fields are self explanatory apart from 'Please Enter Account'. You should use your Inverter ID here. You can get this from your Duracell Energy phone app (3 lines in the top, right hand corner -> Account Information -> Inverter Details -> Inverter ID). It's also listed as 'SN:' on a label on the inverter. 

Once you've created an account and logged in, you may need to create a plant and device.

### Use devtools to grab access tokens
Log in to https://monitoring.duracellenergy.com/ and go to the 'Device > Chart' page. Use DevTools on your browser (press F12 on Chrome or Brave) and go to the Network tab within DevTools. This will show API calls being made by the website. Select 'InverterDetailInfoNewone' (There will be many of these - any one of them will do).

### Use the config flow
Open your HomeAssistant in a new tab and go to Settings->Devices and services->Integrations. Press the '+ Add Integration' button and search for/select 'Duracell Dura-i'. You'll see the config flow and you should copy and paste the requested values from the DevTools tab:
* Authorization Header Value - scroll down in the 'Headers' tab and copy across the long string of characters from the 'Authorization' field.
* Sign - select the 'Payload' tab and copy the long string of characters from the 'sign' field.
* GoodsID - much shorter string of characters above Sign.
* MemberAutoID - another number above Sign.

### Usage Examples
There is a [Home Assistant Graph tab that allows modifying the inverter config](https://github.com/LeeRichardsonUK/duracell_dura_i/blob/main/examples/homeassistant_inverter_control_tab.yaml) available that looks as follows:
<img width="1630" height="935" alt="image" src="https://github.com/user-attachments/assets/2f690d6a-f41d-4ab4-bc00-9ae08e97ce45" />
You can scroll down to see Schedule 2 and 3.

My [Predbat apps.yaml](https://github.com/LeeRichardsonUK/duracell_dura_i/blob/main/examples/PredBat_apps.yaml) to allow predbat to control my inverter.

My [Predbat config.json](https://github.com/LeeRichardsonUK/duracell_dura_i/blob/main/examples/PredBat_config.json).

### Special Features
* Buffers writes to the inverter to send as many registers as possible in a single call. This speeds up register changes.
* The Duracell Inverter contains various energy counters that count in integer kWh. This reduces the accuracy of Predbat plans so the driver includes _precise versions of these counters. These are calibrated to be the same as the inverter counters when the inverter counters change and integrated from power measurements in between. This gives the long-term accuracy of the inverter counters combined with the precision of an integrated counter.

### Drawbacks
* The Duracell website only updates the counters every 5-minutes so updates are not very frequent.
* This is a cloud polling driver so it stops working if the internet connection or servers go down.

### Alternatives
* [Skyline integration using a Waveshare RS485 to Ethernet adapter](https://github.com/iPeel/HA-Skyline)
