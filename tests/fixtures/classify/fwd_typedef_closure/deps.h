/*
 * The forward typedef closure (N1, the QEMU glib/irq shape): typedefs
 * outside the parsed headers whose declarators name other declarations.
 */
typedef int gboolean;
typedef void *gpointer;
typedef gboolean (*GSourceFunc)(gpointer);
typedef struct IRQState *qemu_irq;
