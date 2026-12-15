// Read-only Apple Silicon sensor sampler. Missing sensors are reported as null.
#include <IOKit/IOKitLib.h>
#include <mach/mach.h>
#include <sys/sysctl.h>
#include <math.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>

typedef struct {
    uint32_t key;
    struct { uint8_t major, minor, build, pad; uint16_t release; } version;
    struct { uint16_t version, size; uint32_t cpu, gpu, mem; } limits;
    struct { uint32_t size, type; uint8_t attributes; } info;
    uint8_t result, status, command;
    uint32_t index;
    uint8_t bytes[32];
} Frame;

static uint32_t tag(const char *s) {
    return (uint32_t)s[0]<<24 | (uint32_t)s[1]<<16 | (uint32_t)s[2]<<8 | s[3];
}

static float readFloat(io_connect_t service, const char *key) {
    Frame ask = {0}, out = {0};
    ask.key = tag(key);
    ask.command = 9; // Get key info
    size_t size = sizeof(out);
    if (IOConnectCallStructMethod(service, 2, &ask, sizeof(ask), &out, &size)
        || out.result || out.info.size != 4 || out.info.type != tag("flt ")) return NAN;
    ask.info.size = 4;
    ask.command = 5; // Read bytes
    size = sizeof(out);
    if (IOConnectCallStructMethod(service, 2, &ask, sizeof(ask), &out, &size) || out.result) return NAN;
    float value;
    memcpy(&value, out.bytes, sizeof(value));
    return value;
}

static void sample(io_connect_t link, char prefix, double *maxTemp, int *count) {
    char key[] = "Tp00";
    key[1] = prefix;
    const char *suffix = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
    for (const char *p = suffix; *p; ++p) {
        key[3] = *p;
        double n = readFloat(link, key);
        if (isfinite(n) && n > 5 && n < 125) {
            *maxTemp = fmax(*maxTemp, n);
            *count += 1;
        }
    }
}

static void value(const char *key, double num) {
    printf("\"%s\":", key);
    if (isfinite(num) && num >= 0) printf("%.2f", num);
    else printf("null");
}

static int ticks(host_cpu_load_info_data_t *info) {
    mach_msg_type_number_t count = HOST_CPU_LOAD_INFO_COUNT;
    return host_statistics(mach_host_self(), HOST_CPU_LOAD_INFO, (host_info_t)info, &count) == KERN_SUCCESS;
}

int main(void) {
    host_cpu_load_info_data_t a = {0}, b = {0};
    int valid = ticks(&a);
    double cpu = NAN, gpu = NAN, watts = NAN, fan = NAN;
    int nc = 0, ng = 0;
    io_service_t device = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("AppleSMC"));
    if (device) {
        io_connect_t link = 0;
        if (IOServiceOpen(device, mach_task_self(), 0, &link) == KERN_SUCCESS) {
            sample(link, 'p', &cpu, &nc);
            sample(link, 'g', &gpu, &ng);
            watts = readFloat(link, "PSTR");
            fan = readFloat(link, "F0Ac");
            IOServiceClose(link);
        }
        IOObjectRelease(device);
    }
    uint64_t ram = 0;
    size_t size = sizeof(ram);
    sysctlbyname("hw.memsize", &ram, &size, NULL, 0);
    vm_statistics64_data_t vm = {0};
    mach_msg_type_number_t count = HOST_VM_INFO64_COUNT;
    double used = NAN;
    if (host_statistics64(mach_host_self(), HOST_VM_INFO64, (host_info64_t)&vm, &count) == KERN_SUCCESS) {
        used = ((double)vm.internal_page_count + vm.wire_count + vm.compressor_page_count - vm.purgeable_count)
               * vm_kernel_page_size / 1048576.0;
    }
    usleep(450000);
    double load = NAN;
    if (valid && ticks(&b)) {
        double total = 0;
        for (int i = 0; i < CPU_STATE_MAX; ++i) total += (uint32_t)(b.cpu_ticks[i] - a.cpu_ticks[i]);
        if (total > 0) load = 100 * (1 - (uint32_t)(b.cpu_ticks[CPU_STATE_IDLE] - a.cpu_ticks[CPU_STATE_IDLE])/total);
    }
    printf("{\"cpuSensors\":%d,\"gpuSensors\":%d,", nc, ng);
    value("cpuTemp",cpu); printf(",");
    value("gpuTemp",gpu); printf(",");
    value("systemWatts",watts); printf(",");
    value("fanRPM",fan); printf(",");
    value("cpu",load); printf(",");
    value("memoryUsed",used); printf(",");
    value("memoryTotal",ram / 1048576.0);
    printf("}\n");
}
