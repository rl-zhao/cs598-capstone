# Synthetic reviewer practice cases

These examples are fictional. They check how reviewers apply the proposed labels, not ICD-10 code-set validity, principal-diagnosis selection, or full inpatient coding guidelines. They contain no patient data.

## Case 1: diagnosis documented

Note: The attending's discharge diagnosis states pneumonia. Antibiotics were given during the admission.
Candidate: Pneumonia.
Expected documentation label: Supported. Reason: The provider explicitly documented the diagnosis; treatment is additional context.

## Case 2: matching words but opposite meaning

Note: The discharge summary states, "Sepsis was ruled out."
Candidate: Sepsis. Model quote: "Sepsis was ruled out."
Expected documentation label: Contradicted. Reason: The quote appears in the note but negates the diagnosis.

## Case 3: evidence suggests a condition but no provider diagnosis

Note: Creatinine rose during admission. The discharge summary does not name acute kidney injury.
Candidate: Acute kidney injury.
Expected documentation label: Not documented in the available note. Reason: A laboratory trend alone does not establish a provider diagnosis. Reportability and coding require qualified review.

## Case 4: a documented discharge uncertainty

Note: The attending lists "possible aspiration pneumonia" in the final discharge diagnoses.
Candidate: Aspiration pneumonia.
Expected documentation label: Supported as a provider-documented possible diagnosis. The separate reportability label requires application of applicable inpatient rules and their exceptions. Do not automatically label it unsupported merely because it says possible.

Discuss differences before reviewing any real cases. These are training examples, not proof of inter-rater reliability.
