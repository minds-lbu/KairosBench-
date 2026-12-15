package com.erp.inventory.application;

import com.erp.inventory.domain.model.DocumentNumber;

/** Raised when a document is referenced (typically for reversal) but does not exist (404). */
public class MaterialDocumentNotFound extends RuntimeException {
    public MaterialDocumentNotFound(DocumentNumber number) {
        super("no material document " + number);
    }
}
