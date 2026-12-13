# Minors and payment data: the rules behind the profile

The profile in [`veilbench/minors/`](../veilbench/minors/) follows two published rules. Each page below was opened and read on 2026-12-13, and the sentence the code relies on is quoted from it. This is a description of what the code does, not legal advice and not a compliance certification.

## Payment card data

**PCI Security Standards Council, "FAQ: Can card verification codes/values be stored for card-on-file or recurring transactions?"** (PCI Perspectives blog, posted 2 November 2017). Read 2026-12-13.
<https://blog.pcisecuritystandards.org/faq-can-cvc-be-stored-for-card-on-file-or-recurring-transactions>

- The 3 or 4 digit card verification code (CAV2, CVC2, CVV2 or CID) is "sensitive authentication data (SAD), which, in accordance with PCI DSS Requirement 3.2, must not be stored after authorization". The page uses the requirement number of the PCI DSS version current in 2017; later versions renumber it and this repo did not read them.
- It may be collected to authorise a payment but "it is not permitted to retain card verification codes/values once the specific purchase or transaction for which it was collected has been authorized".
- "The requirement to not store sensitive authentication data cannot be met by the use of cryptographic techniques", and a customer's permission to keep it "has no validity for PCI DSS".
- What the code does with it: a security code is found by the words next to it (CVV, CVC, CID, security code) and every technique in the policy drops it. A token, a mask or a keyed hash of a code is not allowed by the policy loader.

**PCI Security Standards Council, "PCI Data Storage Do's and Don'ts"** (At a Glance fact sheet, PDF). Read 2026-12-13.
<https://listings.pcisecuritystandards.org/pdfs/pci_fs_data_storage.pdf>

- "Be sure to mask PAN whenever it is displayed. The first six and last four digits are the maximum number of digits that may be displayed."
- "Never store the card-validation code or value (three- or four-digit number printed on the front or back of a payment card used to validate card-not-present transactions)."
- What the code does with it: a full card number is never shown. The `mask` technique keeps the last four digits only, which is stricter than the first six and last four the sheet allows. The other techniques drop the number or replace it with a keyed token.

## Children's data

**Federal Trade Commission, "Complying with COPPA: Frequently Asked Questions"**. Read 2026-12-13.
<https://www.ftc.gov/business-guidance/resources/complying-coppa-frequently-asked-questions>

- The Rule "was designed to protect children under age 13". Operators covered by it must "provide direct notice to parents and obtain verifiable parental consent, with limited exceptions, before collecting personal information online from children".
- Its list of personal information includes a first and last name, a home or other physical address, online contact information, a telephone number, "a persistent identifier that can be used to recognize a user over time and across different websites or online services", and information about the child or the parents that is combined with one of those.
- Operators must "retain personal information collected online from a child for only as long as is necessary to fulfill the purpose for which it was collected".
- What the code does with it: age 13 is where the policy gets stricter. For a record whose youngest child is under 13 (and for a record with child fields and no age, which is handled the same way) a child's name, a guardian's contact details, a home address and a school never become a token, and a date of birth never becomes a year of birth, because a keyed token or a year of birth that stays the same across records is a persistent identifier. The policy loader refuses a policy that allows it. Whether a given operator is covered by COPPA, and whether consent was obtained, is outside what a detector can know.

## How a finding becomes an action

[`veilbench/minors/policy.json`](../veilbench/minors/policy.json) maps every label to an action for each of the four techniques (redact, mask, pseudonymize, anonymize), with overrides for the `under13` tier. There is no action that keeps a value. The synthesize technique of the main pipeline is not offered for this profile: a made up name placed next to a real school and swim level can still point at a real child, and the gate cannot tell a made up name from a real one.
