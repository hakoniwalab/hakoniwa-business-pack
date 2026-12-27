#!/bin/sh
set -eu

mkdir /w
cd /w
cp -R /source/atk2-sc1 /source/a-comstack /source/a-rtegen .
chmod -R u+w .
mkdir -p atk2-sc1/cfg/cfg
install -m 755 /usr/local/bin/cfg atk2-sc1/cfg/cfg/cfg
schema=a-rtegen/bin/schema
if [ -d /schema ]; then
    cp /schema/*.xsd "$schema/"
else
    cp /ecu/schema-stand-in.xsd "$schema/AUTOSAR_4-0-3_STRICT.xsd"
fi
find . -type f \( -name '*.sh' -o -name '*.rb' -o -name '*.pl' \) -exec chmod u+x {} +
sh a-rtegen/bin/bin/switch-uncrustify.sh linux
chmod u+x a-rtegen/bin/bin/uncrustify.exe
cd a-rtegen/sample/sc1/HelloAutosarWithCom/hsbrh850f1k_gcc
for ecu in ecu1 ecu2; do
    (
        cd "$ecu"
        bash -e configure.sh
        make depend
        make
        test -s atk2-sc1
    )
done
for ecu in ecu1 ecu2; do
    cp "$ecu/atk2-sc1" "/parts/$ecu.elf"
    chown --reference=/parts "/parts/$ecu.elf"
done
