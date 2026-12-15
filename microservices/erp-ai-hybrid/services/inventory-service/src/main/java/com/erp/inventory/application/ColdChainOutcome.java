package com.erp.inventory.application;

import com.erp.inventory.domain.model.BatchNumber;
import com.erp.inventory.domain.model.DocumentNumber;
import com.erp.inventory.domain.model.ExposureAssessment;

import java.util.Optional;

/**
 * The result of a cold-chain assessment: what was decided, the exposure it was
 * decided on, and the document that carried it into stock.
 *
 * <p>The document is absent when nothing needed posting — either the batch was
 * within budget, or it had no stock left to move. Both are ordinary outcomes,
 * not errors.
 */
public record ColdChainOutcome(BatchNumber batch,
                               ColdChainAction action,
                               Optional<ExposureAssessment> assessment,
                               Optional<DocumentNumber> document) {

    public ColdChainOutcome {
        if (batch == null) throw new IllegalArgumentException("batch required");
        if (action == null) throw new IllegalArgumentException("action required");
        if (assessment == null) throw new IllegalArgumentException("assessment must be present or empty");
        if (document == null) throw new IllegalArgumentException("document must be present or empty");
    }
}
