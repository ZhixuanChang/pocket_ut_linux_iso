SUMMARY = "pocket_ut UIO platform device: module autoload and of_id binding"
DESCRIPTION = "Userspace glue for /dev/uio0 on pocket_ut: modprobe.d injects \
of_id into uio_pdrv_genirq (kernel 6.6 ships an empty of_match_table); \
modules-load.d and /etc/modules cover systemd and sysvinit autoload paths. \
The matching DT node and reserved-memory live in system-user.dtsi."
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

SRC_URI = "file://pocket_ut-uio.conf \
           file://pocket_ut.conf \
           file://modules \
          "

S = "${WORKDIR}"

do_install() {
    install -d ${D}${sysconfdir}/modprobe.d
    install -m 0644 ${WORKDIR}/pocket_ut-uio.conf ${D}${sysconfdir}/modprobe.d/

    install -d ${D}${sysconfdir}/modules-load.d
    install -m 0644 ${WORKDIR}/pocket_ut.conf ${D}${sysconfdir}/modules-load.d/

    install -m 0644 ${WORKDIR}/modules ${D}${sysconfdir}/modules
}

FILES:${PN} = "${sysconfdir}/modprobe.d/pocket_ut-uio.conf \
               ${sysconfdir}/modules-load.d/pocket_ut.conf \
               ${sysconfdir}/modules \
              "
