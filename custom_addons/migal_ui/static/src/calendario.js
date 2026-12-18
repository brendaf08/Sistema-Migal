/** @odoo-module **/

import { DateTimePicker } from "@web/core/datetime/datetime_picker";
import { patch } from "@web/core/utils/patch";

// Oculta la columna de números de semana en los selectores de fecha.
patch(DateTimePicker, {
    defaultProps: { ...DateTimePicker.defaultProps, showWeekNumbers: false },
});
