package com.erp.inventory.domain.port;

import com.erp.inventory.domain.model.DocumentNumber;

/** Outbound port issuing the next material-document number. */
public interface DocumentNumbers {
    DocumentNumber next();
}
