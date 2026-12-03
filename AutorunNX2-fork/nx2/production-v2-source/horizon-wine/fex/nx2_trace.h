#ifndef NX2_FEX_TRACE_H
#define NX2_FEX_TRACE_H
#include <stdint.h>
/* Optional diagnostic extension. Probe QUERY first; ABI v3 is unchanged. */
#define NX2_FEX_TRACE_QUERY_VERSION 0x4e583216u
#define NX2_FEX_TRACE_CALL 16
#define NX2_FEX_RETURN_QUERY_VERSION 0x4e583221u
#define NX2_FEX_REGISTER_RETURN_CALL 17
struct nx2_fex_return_dispatcher { uint64_t address; };
struct nx2_fex_trace { uint64_t stage, value; };
#define NX2_FEX_TRACE_STAGES(X) \
 X(1, PUBLISHED, "publication returned to FEX") \
 X(2, EMIT_END, "dispatcher emission finished") \
 X(3, NAME_BEGIN, "dispatcher naming begin") \
 X(4, DISPATCHER_END, "dispatcher constructor finished") \
 X(5, CORE_DISPATCHER, "InitCore dispatcher returned") \
 X(6, CORE_CONFIG, "signal delegator configured") \
 X(7, CORE_END, "ProcessInit InitCore returned") \
 X(8, HANDLER_END, "exception handler config initialized") \
 X(9, INVALIDATION_END, "invalidation tracker initialized") \
 X(10, IMAGE_END, "image tracker initialized") \
 X(11, MAIN_BEGIN, "main image processing begin") \
 X(12, MAIN_END, "main image processing finished") \
 X(13, NTDLL_END, "ntdll image processing finished") \
 X(14, FEATURES_END, "CPU features initialized") \
 X(15, RETURN_BEGIN, "return trampoline allocation begin") \
 X(16, RETURN_END, "return trampoline allocated") \
 X(17, RETURN_PROTECTED, "return trampoline protection notified") \
 X(18, PROCESS_END, "ProcessInit finished") \
 X(19, THREAD_BEGIN, "ThreadInit begin") \
 X(20, THREAD_ATTACHED, "ThreadInit attached") \
 X(21, THREAD_CREATED, "FEX thread created") \
 X(22, THREAD_END, "ThreadInit finished") \
 X(23, RETURN_WRITTEN, "x86 return byte written") \
 X(24, DISPATCH_EXPORT, "exception dispatcher export resolved") \
 X(25, DISPATCH_INVALID, "exception dispatcher redirection invalid") \
 X(26, DISPATCH_RESOLVED, "exception dispatcher redirection resolved")
#define NX2_FEX_TRACE_STAGE_LIMIT 27
enum {
#define NX2_STAGE_ENUM(id, symbol, label) NX2_TRACE_##symbol = id,
 NX2_FEX_TRACE_STAGES(NX2_STAGE_ENUM)
#undef NX2_STAGE_ENUM
};
#endif
